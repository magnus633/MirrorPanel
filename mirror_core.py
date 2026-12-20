#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Mirror Panel - GUI untuk scrcpy (Windows) + File Transfer (ADB)

Cara pakai:
  1. Taruh file ini di sebelah folder scrcpy-win64-v5.0.1 (atau di dalamnya).
  2. Jalankan file ini (python mirror.py)
  3. Colok HP (USB debugging aktif), klik Refresh, pilih opsi, klik MULAI.
"""
import datetime
import json
import os
import posixpath
import queue
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
import stat
from dataclasses import dataclass
from v3_services import make_manifest, safe_local_path, safe_remote_parent, canonical_remote, check_cancel
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

APP_NAME = "MirrorPanel"
APP_VERSION = "2.3.0-rc1"
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(APP_DIR, "mirror_settings.json")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXE = ".exe" if os.name == "nt" else ""

def resource_path(relative_path):
    """Dapatkan path absolut ke resource, bekerja baik saat .py maupun setelah dibundle .exe (PyInstaller _MEIPASS)."""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

DEFAULTS = {
    # layar & jendela
    "turn_screen_off": False,
    "stay_awake": False,
    "power_off_on_close": False,
    "disable_screensaver": False,
    "fullscreen": False,
    "always_on_top": False,
    "borderless": False,
    "window_title": "",
    "orientation": "Ikuti HP",
    "crop": "",
    # video
    "max_size": "0",
    "bitrate": "8",
    "max_fps": "0",
    "codec": "h264",
    # audio
    "no_audio": False,
    "audio_source": "output",
    "audio_bitrate": "128",
    # kontrol
    "no_control": False,
    "show_touches": False,
    "keyboard": "sdk",
    "mouse": "sdk",
    "no_clipboard": False,
    # rekam
    "record": False,
    "no_playback": False,
    "record_format": "mp4",
    "output_dir": os.path.join(os.path.expanduser("~"), "Videos"),
    # kamera
    "camera": False,
    "camera_facing": "back",
    "camera_size": "",
    # lanjutan
    "extra": "",
}

BUILTIN_PRESETS = {
    "Hemat baterai HP": {
        "turn_screen_off": True, "stay_awake": True,
        "max_size": "1024", "bitrate": "4", "max_fps": "30",
    },
    "Kualitas maksimal": {
        "max_size": "0", "bitrate": "24", "max_fps": "60",
    },
    "Hanya lihat (tanpa kontrol)": {
        "no_control": True,
    },
    "Rekam konten + tampilkan sentuhan": {
        "record": True, "show_touches": True, "bitrate": "12", "max_fps": "60",
    },
    "Rekam tanpa jendela (layar HP mati)": {
        "record": True, "no_playback": True, "turn_screen_off": True, "stay_awake": True,
    },
    "HP jadi kamera/webcam": {
        "camera": True, "camera_facing": "back", "max_size": "1920", "bitrate": "16",
    },
    "Layar HP mati, scrcpy tetap tampil": {
        "turn_screen_off": True, "stay_awake": True, "power_off_on_close": False,
    },
}

ORIENTATIONS = {
    "Ikuti HP": None,
    "0": "0",
    "90": "90",
    "180": "180",
    "270": "270",
    "Flip horizontal": "flip0",
    "Flip vertikal": "flip180",
}

SHORTCUTS = """Shortcut di jendela scrcpy (MOD = Alt kiri):

MOD+f          Fullscreen
MOD+g          Ukuran 1:1 (piksel asli)
MOD+w          Hilangkan border hitam
MOD+h          Home
MOD+b          Back (atau klik kanan)
MOD+s          App switch (recent apps)
MOD+m          Menu
MOD+Atas/Bawah Volume naik/turun
MOD+p          Tombol power
MOD+o          Matikan layar HP (mirroring jalan terus)
MOD+Shift+o    Nyalakan layar HP
MOD+r          Rotasi layar
MOD+n          Buka panel notifikasi
MOD+Shift+n    Tutup panel notifikasi
MOD+c / x / v  Copy / Cut / Paste
MOD+Shift+v    Paste sebagai ketikan
MOD+i          Tampilkan FPS
"""

@dataclass(frozen=True)
class PaneContext:
    position: str
    kind: str
    directory: str
    serial: str | None
    title: str


def validate_child_name(name, windows=False):
    if not isinstance(name, str) or not name or name in (".", ".."):
        raise ValueError("Nama file/folder tidak valid.")
    if "/" in name or "\\" in name or any(ord(ch) < 32 for ch in name):
        raise ValueError("Nama mengandung pemisah path atau karakter kontrol.")
    if windows:
        if any(ch in name for ch in '<>:"|?*') or name.endswith((" ", ".")):
            raise ValueError("Nama tidak didukung Windows.")
        base = name.split(".", 1)[0].upper()
        reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10))}
        if base in reserved:
            raise ValueError("Nama perangkat Windows tidak diizinkan.")
    return name


def child_path(context, name, destructive=False):
    validate_child_name(name, windows=context.kind == "local" and os.name == "nt")
    if context.kind == "local":
        parent = os.path.abspath(context.directory)
        target = os.path.abspath(os.path.join(parent, name))
        if os.path.dirname(target) != parent:
            raise ValueError("Target keluar dari folder.")
        return target
    if context.kind != "android" or not context.serial:
        raise ValueError("Perangkat Android belum dipilih.")
    if not context.directory.startswith("/") or ".." in context.directory.split("/"):
        raise ValueError("Path Android tidak valid.")
    parent = posixpath.normpath(context.directory)
    if destructive and not (
        parent == "/sdcard" or parent.startswith("/sdcard/")
        or (parent.startswith("/storage/") and len(parent.split("/")) >= 3)
    ):
        raise ValueError("Operasi perubahan hanya di penyimpanan pengguna Android.")
    return posixpath.join(parent, name)


def safe_local_delete(path):
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        os.unlink(path)
    elif getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise ValueError("Penghapusan junction/reparse point ditolak.")
    elif stat.S_ISDIR(st.st_mode):
        shutil.rmtree(path)
    else:
        os.remove(path)


def unique_output_name(prefix, serial, extension):
    safe_serial = re.sub(r"[^A-Za-z0-9_-]", "_", serial or "device")[:60]
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return f"{prefix}_{safe_serial}_{stamp}_{uuid.uuid4().hex[:8]}.{extension}"




class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{APP_NAME} — {APP_VERSION}")
        root.geometry("860x840")
        root.minsize(780, 700)
        try:
            ttk.Style().theme_use("vista" if os.name == "nt" else "clam")
        except tk.TclError:
            pass

        self.q = queue.Queue()
        self.procs = {}
        self.devices = {}
        self.device_labels = {}
        self.device_states = {}
        self._search_vars = {"remote": {}}
        self._trees = {}

        self.settings = self.load_settings()
        self.v = {}
        saved = self.settings.get("options", {})
        for k, d in DEFAULTS.items():
            val = saved.get(k, d)
            if isinstance(d, bool):
                self.v[k] = tk.BooleanVar(value=bool(val))
            else:
                self.v[k] = tk.StringVar(value=str(val))
        self.presets = self.settings.get("presets", {})
        self.scrcpy_dir = tk.StringVar(
            value=self.settings.get("scrcpy_dir") or self.find_scrcpy_dir())
        self._sync_binary_paths()
        self.scrcpy_dir.trace_add("write", lambda *_: self._sync_binary_paths())
        self.ip_var = tk.StringVar(value=self.settings.get("wifi_ip", "192.168.1."))
        self.dev_var = tk.StringVar()
        self.preset_var = tk.StringVar()
        self.preview_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Siap.")

        self.build_ui()

        for var in list(self.v.values()) + [self.scrcpy_dir, self.dev_var]:
            var.trace_add("write", lambda *_: self.update_preview())
        self.update_preview()
        self.pump()
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        if os.path.isfile(self.scrcpy_exe()):
            self.log("Engine scrcpy terbundel siap.")
            self.refresh()
        else:
            self.log("Engine scrcpy tidak lengkap. Ekstrak ZIP project lengkap.")

    # ------------------------------------------------------------ settings
    def load_settings(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Format konfigurasi tidak valid")
            for key in ("options", "presets"):
                if not isinstance(data.get(key, {}), dict):
                    data[key] = {}
            return data
        except (OSError, ValueError, TypeError):
            return {}

    def save_settings(self):
        data = {
            "options": {k: var.get() for k, var in self.v.items()},
            "presets": self.presets,
            "scrcpy_dir": self.scrcpy_dir.get(),
            "wifi_ip": self.ip_var.get(),
        }
        try:
            temp = SETTINGS_FILE + ".tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(temp, SETTINGS_FILE)
        except Exception as e:
            self.log(f"Gagal simpan pengaturan: {e}")

    def find_scrcpy_dir(self):
        if os.path.isfile(os.path.join(APP_DIR, "scrcpy" + EXE)):
            return APP_DIR
        try:
            for name in sorted(os.listdir(APP_DIR)):
                p = os.path.join(APP_DIR, name)
                if name.lower().startswith("scrcpy") and os.path.isfile(
                        os.path.join(p, "scrcpy" + EXE)):
                    return p
        except OSError:
            pass
        return ""

    def _sync_binary_paths(self):
        selected = self.scrcpy_dir.get()
        bundled_scrcpy = resource_path("bin/scrcpy" + EXE)
        bundled_adb = resource_path("bin/adb" + EXE)
        selected_scrcpy = os.path.join(selected, "scrcpy" + EXE)
        selected_adb = os.path.join(selected, "adb" + EXE)
        self._scrcpy_path = bundled_scrcpy if os.path.isfile(bundled_scrcpy) else selected_scrcpy
        self._adb_path = (bundled_adb if os.path.isfile(bundled_adb) else
                          selected_adb if os.path.isfile(selected_adb) else "adb")
        self._work_dir_path = (os.path.dirname(self._scrcpy_path)
                               if os.path.isfile(self._scrcpy_path) else
                               selected if os.path.isdir(selected) else None)

    def scrcpy_exe(self):
        return self._scrcpy_path

    def adb_exe(self):
        return self._adb_path

    def work_dir(self):
        return self._work_dir_path

    # ------------------------------------------------------------------ UI
    def build_ui(self):
        r = self.root
        pad = {"padx": 8, "pady": 4}

        # 1. folder scrcpy
        f = ttk.LabelFrame(r, text="1. Folder scrcpy")
        f.pack(fill="x", **pad)
        ttk.Entry(f, textvariable=self.scrcpy_dir).pack(
            side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(f, text="Pilih...", command=self.pick_dir).pack(side="left", padx=2)
        ttk.Button(f, text="Cek versi", command=self.check_version).pack(side="left", padx=6)

        # 2. perangkat
        f = ttk.LabelFrame(r, text="2. Perangkat")
        f.pack(fill="x", **pad)
        row1 = ttk.Frame(f)
        row1.pack(fill="x", padx=6, pady=(6, 2))
        self.dev_combo = ttk.Combobox(row1, textvariable=self.dev_var, state="readonly")
        self.dev_combo.pack(side="left", fill="x", expand=True)
        ttk.Button(row1, text="Refresh", command=self.refresh).pack(side="left", padx=6)
        self.dev_status_var = tk.StringVar(value="")
        ttk.Label(row1, textvariable=self.dev_status_var, foreground="green").pack(side="left", padx=8)

        row2 = ttk.Frame(f)
        row2.pack(fill="x", padx=6, pady=(2, 6))
        ttk.Label(row2, text="Wi-Fi (IP[:port]):").pack(side="left")
        ttk.Entry(row2, textvariable=self.ip_var, width=22).pack(side="left", padx=4)
        ttk.Button(row2, text="Connect", command=self.wifi_connect).pack(side="left", padx=2)
        ttk.Button(row2, text="Pairing (Android 11+)", command=self.wifi_pair).pack(side="left", padx=2)
        ttk.Button(row2, text="USB -> Wi-Fi otomatis", command=self.usb_to_wifi).pack(side="left", padx=2)
        ttk.Button(row2, text="Putus semua", command=self.wifi_disconnect).pack(side="left", padx=2)

        # 3. opsi
        f = ttk.LabelFrame(r, text="3. Opsi")
        f.pack(fill="x", **pad)
        self.nb = ttk.Notebook(f)
        self.nb.pack(fill="x", padx=6, pady=6)
        self.build_tabs()

        # preset
        f = ttk.LabelFrame(r, text="Preset (sekali klik)")
        f.pack(fill="x", **pad)
        self.preset_combo = ttk.Combobox(f, textvariable=self.preset_var, state="readonly", width=38)
        self.preset_combo.pack(side="left", padx=6, pady=6)
        self.refresh_presets()
        ttk.Button(f, text="Terapkan", command=self.apply_preset).pack(side="left", padx=2)
        ttk.Button(f, text="Simpan pengaturan sbg preset...", command=self.save_preset).pack(side="left", padx=2)
        ttk.Button(f, text="Hapus", command=self.delete_preset).pack(side="left", padx=2)
        ttk.Button(f, text="Tips autentikasi", command=self.show_auth_tips).pack(side="left", padx=2)

        # perintah
        f = ttk.LabelFrame(r, text="Perintah yang akan dijalankan")
        f.pack(fill="x", **pad)
        e = ttk.Entry(f, textvariable=self.preview_var, state="readonly")
        e.pack(side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(f, text="Copy", command=self.copy_preview).pack(side="left", padx=6)

        # tombol utama
        f = ttk.Frame(r)
        f.pack(fill="x", **pad)
        self.start_btn = ttk.Button(f, text="MULAI MIRRORING", command=self.start)
        self.start_btn.pack(side="left", ipadx=14, ipady=6)
        ttk.Button(f, text="Stop", command=self.stop).pack(side="left", padx=6, ipady=6)
        ttk.Separator(f, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(f, text="Screenshot", command=self.screenshot).pack(side="left", padx=2)
        ttk.Button(f, text="Install APK", command=self.install_apk).pack(side="left", padx=2)
        ttk.Button(f, text="App Manager", command=self.open_app_manager).pack(side="left", padx=2)
        
        # --- FITUR BARU: FILE TRANSFER ---
        ttk.Button(f, text="File Transfer (PC <-> HP)", command=self.open_file_manager).pack(side="left", padx=2)
        # --------------------------------
        
        ttk.Button(f, text="Layar HP tidur", command=lambda: self.keyevent("223")).pack(side="left", padx=2)
        ttk.Button(f, text="Layar HP bangun", command=lambda: self.keyevent("224")).pack(side="left", padx=2)
        ttk.Button(f, text="Folder output", command=self.open_output).pack(side="left", padx=2)
        ttk.Button(f, text="Shortcut", command=lambda: messagebox.showinfo("Shortcut scrcpy", SHORTCUTS)).pack(side="left", padx=2)

        # log
        f = ttk.LabelFrame(r, text="Log")
        f.pack(fill="both", expand=True, **pad)
        self.logbox = tk.Text(f, height=10, wrap="word", state="disabled",
                              font=("Consolas", 9))
        sb = ttk.Scrollbar(f, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(fill="both", expand=True, padx=(6, 0), pady=6)
        ttk.Label(r, textvariable=self.status_var, anchor="w").pack(fill="x", padx=10, pady=(0, 6))

    def tab(self, title):
        fr = ttk.Frame(self.nb, padding=10)
        self.nb.add(fr, text=title)
        return fr

    def chk(self, p, text, key, row, hint=None):
        ttk.Checkbutton(p, text=text, variable=self.v[key]).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=2)
        if hint:
            ttk.Label(p, text=hint, foreground="gray").grid(
                row=row, column=3, sticky="w", padx=10)

    def combo(self, p, text, key, values, row, readonly=False, width=14):
        ttk.Label(p, text=text).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
        ttk.Combobox(p, textvariable=self.v[key], values=values, width=width,
                     state="readonly" if readonly else "normal").grid(row=row, column=1, sticky="w")

    def entry(self, p, text, key, row, width=24, hint=None):
        ttk.Label(p, text=text).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 8))
        ttk.Entry(p, textvariable=self.v[key], width=width).grid(row=row, column=1, sticky="w")
        if hint:
            ttk.Label(p, text=hint, foreground="gray").grid(row=row, column=2, sticky="w", padx=8)

    def build_tabs(self):
        # Layar & jendela
        t = self.tab("Layar & Jendela")
        self.chk(t, "Matikan layar HP saat mirroring", "turn_screen_off", 0,
                 "HP tetap jalan, layarnya gelap")
        self.chk(t, "Jaga HP tetap nyala (stay awake)", "stay_awake", 1, "Hanya saat dicolok USB/charger")
        self.chk(t, "Matikan layar HP saat app ditutup", "power_off_on_close", 2)
        self.chk(t, "Matikan screensaver PC", "disable_screensaver", 3)
        self.chk(t, "Fullscreen", "fullscreen", 4)
        self.chk(t, "Selalu di atas (always on top)", "always_on_top", 5)
        self.chk(t, "Tanpa border jendela", "borderless", 6)
        self.entry(t, "Judul jendela:", "window_title", 7)
        self.combo(t, "Rotasi tampilan:", "orientation", list(ORIENTATIONS), 8, readonly=True)
        self.entry(t, "Crop (lebar:tinggi:x:y):", "crop", 9, hint="contoh 1080:1200:0:300")

        # Video
        t = self.tab("Video")
        self.combo(t, "Resolusi maks (px sisi terpanjang):", "max_size",
                   ["0", "480", "720", "1024", "1280", "1920"], 0)
        ttk.Label(t, text="0 = resolusi asli", foreground="gray").grid(row=0, column=2, padx=8)
        self.combo(t, "Bitrate video (Mbps):", "bitrate",
                   ["2", "4", "8", "12", "16", "24", "32"], 1)
        self.combo(t, "FPS maks:", "max_fps", ["0", "15", "30", "60", "90", "120"], 2)
        ttk.Label(t, text="0 = default", foreground="gray").grid(row=2, column=2, padx=8)
        self.combo(t, "Codec video:", "codec", ["h264", "h265", "av1"], 3, readonly=True)

        # Audio & kontrol
        t = self.tab("Audio & Kontrol")
        self.chk(t, "Matikan audio", "no_audio", 0)
        self.combo(t, "Sumber audio:", "audio_source", ["output", "playback", "mic"], 1, readonly=True)
        ttk.Label(t, text="output = suara HP ke PC, mic = mikrofon HP",
                  foreground="gray").grid(row=1, column=2, padx=8)
        self.combo(t, "Bitrate audio (kbps):", "audio_bitrate", ["64", "128", "192", "256"], 2)
        ttk.Separator(t).grid(row=3, column=0, columnspan=4, sticky="ew", pady=8)
        self.chk(t, "Hanya lihat (nonaktifkan kontrol mouse/keyboard)", "no_control", 4)
        self.chk(t, "Tampilkan titik sentuhan di layar HP", "show_touches", 5)
        self.chk(t, "Matikan sinkron clipboard otomatis", "no_clipboard", 6)
        self.combo(t, "Mode keyboard:", "keyboard", ["sdk", "uhid", "aoa"], 7, readonly=True)
        ttk.Label(t, text="uhid/aoa = keyboard fisik, ngetik lebih lancar",
                  foreground="gray").grid(row=7, column=2, padx=8)
        self.combo(t, "Mode mouse:", "mouse", ["sdk", "uhid", "aoa"], 8, readonly=True)

        # Rekam
        t = self.tab("Rekam")
        self.chk(t, "Rekam layar ke file", "record", 0)
        self.chk(t, "Rekam saja, tanpa jendela mirroring", "no_playback", 1)
        self.combo(t, "Format:", "record_format", ["mp4", "mkv"], 2, readonly=True)
        ttk.Label(t, text="Folder simpan (rekaman & screenshot):").grid(
            row=3, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Entry(t, textvariable=self.v["output_dir"], width=52).grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Button(t, text="Pilih...", command=self.pick_output).grid(row=4, column=3, padx=6)

        # Kamera
        t = self.tab("Kamera")
        self.chk(t, "Pakai kamera HP (bukan layar)", "camera", 0,
                 "Cocok buat foto/video produk, butuh Android 12+")
        self.combo(t, "Kamera:", "camera_facing", ["back", "front", "external"], 1, readonly=True)
        self.entry(t, "Ukuran kamera:", "camera_size", 2, width=14, hint="contoh 1920x1080 (kosong = default)")

        # Lanjutan
        t = self.tab("Lanjutan")
        ttk.Label(t, text="Argumen tambahan (langsung ditambah ke perintah scrcpy):").pack(anchor="w")
        ttk.Entry(t, textvariable=self.v["extra"], width=80).pack(anchor="w", pady=4)
        ttk.Label(t, text="Contoh: --video-buffer=50 --window-x=100 --window-y=100\n"
                          "Lihat daftar lengkap: scrcpy --help",
                  foreground="gray").pack(anchor="w")

    # ------------------------------------------------------------- helpers
    def bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def ui(self, fn):
        self.q.put(fn)

    def pump(self):
        # Limit work per tick; one broken callback must not stop the queue.
        for _ in range(100):
            try:
                fn = self.q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                try:
                    self.log(f"Callback gagal: {e}")
                except Exception:
                    pass
        try:
            self.root.after(100, self.pump)
        except tk.TclError:
            pass

    def log(self, text):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", text + "\n")
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 3000:
            self.logbox.delete("1.0", f"{lines - 3000}.0")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def adb(self, args, timeout=25):
        rc, out = self.adb_result(args, timeout)
        if rc != 0:
            return f"ERROR ({rc}): {out}"
        return out

    def adb_result(self, args, timeout=25):
        try:
            r = subprocess.run([self.adb_exe()] + list(args),
                               capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout,
                               creationflags=NO_WINDOW, cwd=self.work_dir(), shell=False)
            return r.returncode, (r.stdout + r.stderr).strip()
        except subprocess.TimeoutExpired:
            return 124, "adb timeout"
        except Exception as e:
            return 1, str(e)

    def current_serial(self):
        label = self.dev_var.get()
        serial = self.device_labels.get(label) or self.devices.get(label)
        if serial and self.device_states.get(serial) == "device":
            return serial
        return None

    def need_device(self):
        s = self.current_serial()
        if not s:
            messagebox.showinfo("Perangkat", "Belum ada perangkat online dan diotorisasi. Colok HP lalu klik Refresh.")
        return s

    # ------------------------------------------------------------- folder
    def pick_dir(self):
        d = filedialog.askdirectory(title="Pilih folder scrcpy (yang ada scrcpy.exe)")
        if d:
            self.scrcpy_dir.set(d)
            if os.path.isfile(self.scrcpy_exe()):
                self.refresh()
            else:
                messagebox.showwarning("scrcpy", "scrcpy.exe tidak ada di folder itu.")

    def pick_output(self):
        d = filedialog.askdirectory(title="Pilih folder simpan")
        if d:
            self.v["output_dir"].set(d)

    def open_output(self):
        self.open_folder(self.v["output_dir"].get())

    def open_folder(self, path):
        os.makedirs(path, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(path)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as e:
            self.log(f"Gagal buka folder: {e}")

    def check_version(self):
        def work():
            try:
                r = subprocess.run([self.scrcpy_exe(), "--version"], capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=15,
                                   creationflags=NO_WINDOW, cwd=self.work_dir())
                lines = (r.stdout + r.stderr).strip().splitlines()
                msg = lines[0] if lines else "(tidak ada output)"
            except Exception as e:
                msg = f"ERROR: {e}"
            self.ui(lambda: self.log("scrcpy: " + msg))
        self.bg(work)

    # ------------------------------------------------------------ devices
    def refresh(self):
        def work():
            out = self.adb(["devices", "-l"])
            self.ui(lambda: self.set_devices(out))
        self.status_var.set("Mencari perangkat...")
        self.bg(work)

    def set_devices(self, out):
        old_serial = self.device_labels.get(self.dev_var.get()) or self.devices.get(self.dev_var.get())
        devs, states = {}, {}
        if out.startswith("ERROR"):
            self.log(out)
            self.status_var.set("Gagal refresh perangkat.")
            return
        for line in out.splitlines():
            parts = line.strip().split()
            if len(parts) < 2:
                continue
            serial, state = parts[:2]
            if state not in ("device", "offline", "unauthorized", "recovery", "sideload", "bootloader"):
                continue
            match = re.search(r"model:(\S+)", line)
            name = match.group(1).replace("_", " ") if match else serial
            label = f"{name}  [{serial}]"
            if state != "device":
                label += f"  - {state}"
                if state == "unauthorized":
                    self.log(f"{serial}: izinkan USB debugging di HP.")
            else:
                devs[label] = serial
            states[serial] = state
        self.devices = devs
        self.device_states = states
        self._refresh_device_labels(old_serial)
        self.status_var.set(f"{len(devs)} perangkat siap; {len(states)} terdeteksi.")

    def _refresh_device_labels(self, selected_serial=None):
        if selected_serial is None:
            selected_serial = self.device_labels.get(self.dev_var.get()) or self.devices.get(self.dev_var.get())
        labels = {}
        for label, serial in self.devices.items():
            active = serial in self.procs and self.procs[serial].poll() is None
            labels[label + ("  [MIRRORING]" if active else "")] = serial
        self.device_labels = labels
        self.dev_combo["values"] = list(labels)
        selection = next((k for k, v in labels.items() if v == selected_serial), next(iter(labels), ""))
        if self.dev_var.get() != selection:
            self.dev_var.set(selection)
        active_count = sum(p.poll() is None for p in self.procs.values())
        self.dev_status_var.set(f"{active_count} perangkat sedang mirroring" if active_count
                                else "Tidak ada yang mirroring")

    # --------------------------------------------------------------- wifi
    def wifi_connect(self):
        ip = self.ip_var.get().strip()
        if not ip:
            return
        if ":" not in ip:
            ip += ":5555"

        def work():
            out = self.adb(["connect", ip], timeout=20)
            self.ui(lambda: self.log("adb connect: " + out))
            self.ui(self.refresh)
        self.bg(work)

    def wifi_pair(self):
        addr = simpledialog.askstring(
            "Pairing", "IP:port pairing\n(HP: Developer options > Wireless debugging > Pair device with pairing code)")
        if not addr:
            return
        code = simpledialog.askstring("Pairing", "Kode pairing 6 digit:")
        if not code:
            return

        def work():
            out = self.adb(["pair", addr.strip(), code.strip()], timeout=30)
            self.ui(lambda: self.log("adb pair: " + out.replace(code.strip(), "[redacted]")))
        self.bg(work)

    def usb_to_wifi(self):
        s = self.need_device()
        if not s:
            return
        if ":" in s:
            messagebox.showinfo("Wi-Fi", "Perangkat ini sudah lewat Wi-Fi. Pilih yang tersambung USB.")
            return

        def work():
            out = self.adb(["-s", s, "shell", "ip", "-f", "inet", "addr", "show", "wlan0"])
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", out)
            if not m:
                self.ui(lambda: self.log("Gagal ambil IP HP. Pastikan HP tersambung Wi-Fi.\n" + out))
                return
            ip = m.group(1)
            o1 = self.adb(["-s", s, "tcpip", "5555"])
            time.sleep(2)
            o2 = self.adb(["connect", f"{ip}:5555"])
            self.ui(lambda: self.ip_var.set(ip))
            self.ui(lambda: self.log(f"{o1}\n{o2}\nSekarang kabel USB boleh dicabut."))
            self.ui(self.refresh)
        self.bg(work)

    def wifi_disconnect(self):
        def work():
            out = self.adb(["disconnect"])
            self.ui(lambda: self.log("adb disconnect: " + out))
            self.ui(self.refresh)
        self.bg(work)

    # ------------------------------------------------------------ command
    def build_cmd(self, serial=None, real=False):
        g = lambda k: self.v[k].get()
        c = [self.scrcpy_exe()]
        if serial:
            c += ["-s", serial]
        cam = g("camera")

        if cam:
            c += ["--video-source=camera", f"--camera-facing={g('camera_facing')}"]
            if g("camera_size").strip():
                c.append(f"--camera-size={g('camera_size').strip()}")
            c.append("--no-control")
        else:
            if g("turn_screen_off"):
                c.append("--turn-screen-off")
            if g("stay_awake"):
                c.append("--stay-awake")
            if g("power_off_on_close"):
                c.append("--power-off-on-close")
            if g("show_touches"):
                c.append("--show-touches")
            if g("no_control"):
                c.append("--no-control")
            else:
                if g("keyboard") != "sdk":
                    c.append(f"--keyboard={g('keyboard')}")
                if g("mouse") != "sdk":
                    c.append(f"--mouse={g('mouse')}")
                if g("no_clipboard"):
                    c.append("--no-clipboard-autosync")
            if g("crop").strip():
                c.append(f"--crop={g('crop').strip()}")

        if g("disable_screensaver"):
            c.append("--disable-screensaver")
        if g("fullscreen"):
            c.append("--fullscreen")
        if g("always_on_top"):
            c.append("--always-on-top")
        if g("borderless"):
            c.append("--window-borderless")
        if g("window_title").strip():
            c.append(f"--window-title={g('window_title').strip()}")
        ori = ORIENTATIONS.get(g("orientation"))
        if ori:
            c.append(f"--display-orientation={ori}")

        mx = g("max_size").strip()
        if mx.isdigit() and int(mx) > 0:
            c.append(f"--max-size={mx}")
        br = g("bitrate").strip()
        if br.isdigit() and int(br) > 0:
            c.append(f"--video-bit-rate={br}M")
        fps = g("max_fps").strip()
        if fps.isdigit() and int(fps) > 0:
            c.append(f"--max-fps={fps}")
        if g("codec") != "h264":
            c.append(f"--video-codec={g('codec')}")

        if g("no_audio"):
            c.append("--no-audio")
        else:
            if g("audio_source") != "output":
                c.append(f"--audio-source={g('audio_source')}")
            ab = g("audio_bitrate").strip()
            if ab.isdigit() and ab != "128":
                c.append(f"--audio-bit-rate={ab}K")

        if g("record"):
            path = os.path.join(g("output_dir"), unique_output_name("mirror", serial, g("record_format")))
            if real:
                os.makedirs(g("output_dir"), exist_ok=True)
            c.append(f"--record={path}")
            if g("no_playback"):
                c.append("--no-playback")

        if g("extra").strip():
            try:
                c += shlex.split(g("extra").strip())
            except Exception:
                pass
        return c

    def update_preview(self):
        try:
            self.preview_var.set(subprocess.list2cmdline(self.build_cmd(self.current_serial())))
        except Exception:
            pass

    def copy_preview(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.preview_var.get())
        self.status_var.set("Perintah dicopy.")

    # ---------------------------------------------------------- run/stop
    def start(self):
        if not os.path.isfile(self.scrcpy_exe()):
            messagebox.showerror("scrcpy", "Engine scrcpy belum ditemukan. Ekstrak ZIP lengkap.")
            return
        serial = self.current_serial()
        if not serial:
            messagebox.showinfo("Perangkat", "Belum ada perangkat. Colok HP lalu klik Refresh.")
            return
        p0 = self.procs.get(serial)
        if p0 and p0.poll() is None:
            messagebox.showinfo("Mirroring", "Perangkat ini sudah sedang mirroring.")
            return

        try:
            cmd = self.build_cmd(serial, real=True)
        except OSError as e:
            messagebox.showerror("Output folder", str(e), parent=self.root)
            return
        self.log("$ " + subprocess.list2cmdline(cmd))
        env = dict(os.environ)
        if os.path.isfile(self.adb_exe()):
            env["ADB"] = self.adb_exe()
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace", bufsize=1,
                                 creationflags=NO_WINDOW, cwd=self.work_dir(), env=env)
        except Exception as e:
            self.log(f"Gagal menjalankan scrcpy: {e}")
            return
        self.procs[serial] = p
        self.status_var.set(f"Mirroring berjalan ({len(self.procs)}).")
        self.save_settings()
        self.ui(self._refresh_device_labels)

        def reader():
            for line in p.stdout:
                line = line.rstrip()
                if line:
                    self.ui(lambda l=line: self.log(l))
            code = p.wait()
            self.ui(lambda: self.on_done(serial, code, p))
        self.bg(reader)

    def on_done(self, serial, code, process=None):
        if process is not None and self.procs.get(serial) is not process:
            return
        self.procs.pop(serial, None)
        self.log(f"[{serial}] scrcpy berhenti (kode {code})."
                 + ("" if code == 0 else " Cek pesan error di atas."))
        self.status_var.set(f"Mirroring berjalan ({len(self.procs)})." if self.procs else "Siap.")
        self.ui(self._refresh_device_labels)

    def stop(self):
        for p in list(self.procs.values()):
            try:
                p.terminate()
            except Exception:
                pass
        self.ui(self._refresh_device_labels)

    # -------------------------------------------------------------- tools
    def screenshot(self):
        s = self.need_device()
        if not s:
            return
        d = self.v["output_dir"].get()

        def work():
            try:
                os.makedirs(d, exist_ok=True)
                r = subprocess.run([self.adb_exe(), "-s", s, "exec-out", "screencap", "-p"],
                                   capture_output=True, timeout=30,
                                   creationflags=NO_WINDOW, cwd=self.work_dir())
                if r.stdout[:4] != b"\x89PNG":
                    raise RuntimeError(r.stderr.decode("utf-8", "replace") or "data bukan PNG")
                path = os.path.join(d, unique_output_name("screenshot", s, "png"))
                with open(path, "wb") as f:
                    f.write(r.stdout)
                self.ui(lambda: self.log("Screenshot disimpan: " + path))
            except Exception as e:
                self.ui(lambda message=str(e): self.log(f"Screenshot gagal: {message}"))
        self.bg(work)

    def install_apk(self):
        s = self.need_device()
        if not s:
            return
        path = filedialog.askopenfilename(title="Pilih APK", filetypes=[("APK", "*.apk")])
        if not path:
            return

        def work():
            self.ui(lambda: self.log("Menginstall APK..."))
            out = self.adb(["-s", s, "install", "-r", path], timeout=180)
            self.ui(lambda: self.log("adb install: " + out))
        self.bg(work)

    def keyevent(self, code):
        s = self.need_device()
        if not s:
            return

        def work():
            out = self.adb(["-s", s, "shell", "input", "keyevent", code])
            if out:
                self.ui(lambda: self.log(out))
        self.bg(work)

    def open_app_manager(self):
        s = self.need_device()
        if not s:
            return
        AppManagerWindow(self.root, self, s)

    # --- FITUR BARU: Buka File Manager ---
    def open_file_manager(self):
        s = self.need_device()
        if not s:
            return
        FileTransferWindow(self.root, self, s)

    # ------------------------------------------------------------ presets
    def all_presets(self):
        d = dict(BUILTIN_PRESETS)
        d.update(self.presets)
        return d

    def refresh_presets(self):
        names = list(self.all_presets())
        self.preset_combo["values"] = names
        if names and self.preset_var.get() not in names:
            self.preset_var.set(names[0])

    def set_var(self, key, val):
        var = self.v[key]
        if isinstance(DEFAULTS[key], bool):
            var.set(bool(val))
        else:
            var.set(str(val))

    def apply_preset(self):
        data = self.all_presets().get(self.preset_var.get())
        if data is None:
            return
        for k, d in DEFAULTS.items():
            if k in ("output_dir", "extra"):
                continue
            self.set_var(k, d)
        for k, val in data.items():
            if k in DEFAULTS:
                self.set_var(k, val)
        self.status_var.set(f"Preset '{self.preset_var.get()}' diterapkan.")

    def show_auth_tips(self):
        messagebox.showinfo(
            "Layar hitam saat autentikasi",
            "Pakai preset 'Layar HP mati, scrcpy tetap tampil' untuk mematikan "
            "layar fisik HP sambil mempertahankan tampilan mirroring. Opsi ini "
            "memang menambahkan --turn-screen-off.\n\n"
            "Kalau layar tetap hitam tepat saat fingerprint atau PIN muncul, Android "
            "atau aplikasi pembayaran mungkin menyembunyikan tampilan autentikasi "
            "dari screen capture demi keamanan. scrcpy tidak bisa memaksa tampilan "
            "sensitif itu muncul atau melewati autentikasi.\n\n"
            "Untuk membangunkan layar HP sementara, gunakan tombol 'Layar HP bangun'. "
            "Setelah autentikasi, scrcpy dapat mematikan layar HP lagi. 'Jaga HP tetap "
            "nyala' mencegah perangkat tidur saat USB/charger tersambung.",
        )

    def save_preset(self):
        name = simpledialog.askstring("Simpan preset", "Nama preset:")
        if not name:
            return
        name = name.strip()
        if name in BUILTIN_PRESETS:
            messagebox.showwarning("Preset", "Nama itu dipakai preset bawaan. Pakai nama lain.")
            return
        self.presets[name] = {k: var.get() for k, var in self.v.items() if k != "output_dir"}
        self.save_settings()
        self.refresh_presets()
        self.preset_var.set(name)
        self.status_var.set(f"Preset '{name}' tersimpan.")

    def delete_preset(self):
        name = self.preset_var.get()
        if name in self.presets:
            del self.presets[name]
            self.save_settings()
            self.refresh_presets()
        else:
            messagebox.showinfo("Preset", "Preset bawaan tidak bisa dihapus.")

    # -------------------------------------------------------------- close
    def on_close(self):
        if any(isinstance(w, FileTransferWindow) and w._transfer_busy for w in self.root.winfo_children()):
            messagebox.showinfo("Transfer berlangsung", "Tunggu seluruh transfer selesai sebelum keluar.", parent=self.root)
            return
        self.stop()
        self.save_settings()
        self.root.destroy()


# =====================================================================
# KELAS BARU: FILE TRANSFER WINDOW (ADB Push/Pull)
# =====================================================================
class FileTransferWindow(tk.Toplevel):
    def __init__(self, parent, app, serial):
        super().__init__(parent)
        self.app = app
        self.serial = serial
        self.title(f"File Transfer - {serial}")
        self.geometry("1100x680")
        self.minsize(850, 520)

        self.local_path = tk.StringVar(value=os.path.expanduser("~"))
        self.remote_path = tk.StringVar(value="/sdcard/")
        self.status_var = tk.StringVar(value="Pilih file atau folder, lalu gunakan Ctrl+C dan Ctrl+V.")
        self.active_side = "left"
        self.clipboard_side = None
        self.clipboard_context = None
        self._listing_generation = {"left": 0, "right": 0}
        self._transfer_busy = False
        self.clipboard_items = []
        self._panes = {
            "left": {
                "side_type": "local",
                "serial": None,
                "title": "PC Lokal",
                "path_var": self.local_path,
                "entries": {},
                "items": [],
                "sort": ("name", False),
                "search_var": tk.StringVar(),
                "tree": None,
                "address": None,
            },
            "right": {
                "side_type": "android",
                "serial": self.serial,
                "title": "Android",
                "path_var": self.remote_path,
                "entries": {},
                "items": [],
                "sort": ("name", False),
                "search_var": tk.StringVar(),
                "tree": None,
                "address": None,
            },
        }

        self.transfer_mode = tk.StringVar(value="PC → HP")
        self.source_serial_var = tk.StringVar()
        self.dest_serial_var = tk.StringVar()
        self._mode_frame = None
        self._source_combo = None
        self._dest_combo = None
        self._remote_serial_override = None

        self.ctx_menu = tk.Menu(self, tearoff=0)
        self.ctx_menu.add_command(label="New Folder", command=self._ctx_new_folder)
        self.ctx_menu.add_command(label="Rename...", command=self._ctx_rename)
        self.ctx_menu.add_command(label="Delete", command=self._ctx_delete)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Refresh", command=self.refresh_both)

        self.protocol("WM_DELETE_WINDOW", self.close_transfer_window)
        self.build_ui()
        self.refresh_pane("left")
        self.refresh_pane("right")
        self.bind("<Control-c>", self.copy_selected)
        self.bind("<Control-C>", self.copy_selected)
        self.bind("<Control-v>", self.paste)
        self.bind("<Control-V>", self.paste)
        self.bind("<F5>", self.refresh_both)
        self.bind("<BackSpace>", self.go_up_active)

    def close_transfer_window(self):
        if self._transfer_busy:
            messagebox.showinfo("Transfer berlangsung",
                                "Tunggu transfer selesai sebelum menutup jendela.", parent=self)
            return
        self.destroy()

    def build_ui(self):
        style = ttk.Style(self)
        style.configure("Transfer.Treeview", rowheight=27)
        style.configure("Transfer.Title.TLabel", font=("", 15, "bold"))

        header = ttk.Frame(self, padding=(16, 12, 16, 8))
        header.pack(fill="x")
        ttk.Label(header, text="File Transfer", style="Transfer.Title.TLabel").pack(anchor="w")
        ttk.Label(header, text=f"PC  ↔  Android    •    {self.serial}").pack(anchor="w", pady=(3, 0))

        toolbar = ttk.Frame(self, padding=(12, 5))
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Copy  Ctrl+C", command=self.copy_selected).pack(side="left", padx=(0, 5))
        ttk.Button(toolbar, text="Paste  Ctrl+V", command=self.paste).pack(side="left", padx=5)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=9)
        ttk.Button(toolbar, text="Salin →  (kiri ke kanan)", command=self.transfer).pack(side="left", padx=5)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=9)
        ttk.Label(toolbar, text="Mode:").pack(side="left", padx=(4, 2))
        mode_combo = ttk.Combobox(toolbar, textvariable=self.transfer_mode, width=16, state="readonly")
        mode_combo["values"] = ("PC → HP", "HP → PC", "HP → HP")
        mode_combo.pack(side="left", padx=(0, 6))
        mode_combo.bind("<<ComboboxSelected>>", lambda _e: self.change_mode())
        ttk.Button(toolbar, text="Refresh  F5", command=self.refresh_both).pack(side="right")

        self._mode_frame = ttk.Frame(toolbar, padding=(8, 0))
        self._mode_frame.pack(side="right")
        ttk.Label(self._mode_frame, text="Sumber:").pack(side="left", padx=(0, 2))
        self._source_combo = ttk.Combobox(self._mode_frame, textvariable=self.source_serial_var, width=20, state="readonly")
        self._source_combo.pack(side="left", padx=(0, 6))
        ttk.Label(self._mode_frame, text="Tujuan:").pack(side="left", padx=(0, 2))
        self._dest_combo = ttk.Combobox(self._mode_frame, textvariable=self.dest_serial_var, width=20, state="readonly")
        self._dest_combo.pack(side="left", padx=(0, 6))
        self._source_combo.bind("<<ComboboxSelected>>", lambda _e: self.change_mode())
        self._dest_combo.bind("<<ComboboxSelected>>", lambda _e: self.change_mode())

        bookmarks = ttk.Frame(self, padding=(12, 0, 12, 4))
        bookmarks.pack(fill="x")
        ttk.Label(bookmarks, text="Folder cepat Android:").pack(side="left", padx=(0, 6))
        for label, path in (
            ("/sdcard", "/sdcard"),
            ("Download", "/sdcard/Download"),
            ("Documents", "/sdcard/Documents"),
            ("Android/data", "/sdcard/Android/data"),
        ):
            ttk.Button(bookmarks, text=label, width=16,
                       command=lambda p=path: self.go_remote_path(p)).pack(side="left", padx=2)

        panes = ttk.Frame(self, padding=(12, 4, 12, 8))
        panes.pack(fill="both", expand=True)
        panes.columnconfigure(0, weight=1, uniform="panes")
        panes.columnconfigure(1, weight=1, uniform="panes")
        panes.rowconfigure(0, weight=1)

        self.left_list, self.left_address = self._build_pane(
            panes, "PC Lokal", self.local_path, self.up_left, self.mkdir_left, "left", "local", None)
        self.right_list, self.right_address = self._build_pane(
            panes, "Android", self.remote_path, self.up_right, self.mkdir_right, "right", "android", self.serial)

        self._apply_mode_panes()

        footer = ttk.Frame(self, padding=(14, 6, 14, 10))
        footer.pack(fill="x")
        ttk.Separator(footer).pack(fill="x", pady=(0, 7))
        ttk.Label(footer, text="Enter: buka folder   •   Double-click: navigasi").pack(
            side="right", padx=(10, 0))
        self.progress = ttk.Progressbar(footer, mode="determinate", maximum=100, length=190)
        self.progress.pack(side="right", padx=8)
        ttk.Label(footer, textvariable=self.status_var, anchor="w").pack(
            side="left", fill="x", expand=True)

    def _build_pane(self, parent, title, path_var, up_command, mkdir_command, position, side_type, serial, compact=False):
        pane = ttk.LabelFrame(parent, text=title, padding=8)
        col = 0 if position == "left" else 1
        pane.grid(row=0, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0))
        pane.columnconfigure(0, weight=1)
        pane.rowconfigure(2, weight=1)
        self._panes[position]["frame"] = pane

        address = ttk.Frame(pane)
        address.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        address.columnconfigure(1, weight=1)
        ttk.Button(address, text="↑", width=3, command=up_command).grid(row=0, column=0, padx=(0, 5))
        entry = ttk.Entry(address, textvariable=path_var)
        entry.grid(row=0, column=1, sticky="ew")
        entry.bind("<Return>", lambda _event, p=position: self.navigate(p))
        if not compact:
            ttk.Button(address, text="New folder", command=mkdir_command).grid(row=0, column=2, padx=(5, 0))

        search_row = ttk.Frame(pane)
        search_row.grid(row=1, column=0, sticky="ew", pady=(0, 6))
        search_row.columnconfigure(1, weight=1)
        ttk.Label(search_row, text="Cari:").grid(row=0, column=0, padx=(0, 5))
        search_var = tk.StringVar()
        ttk.Entry(search_row, textvariable=search_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(search_row, text="✕", width=3,
                   command=lambda: search_var.set("")).grid(row=0, column=2, padx=(4, 0))
        search_var.trace_add("write", lambda *_: self._render_pane(position))

        tree = ttk.Treeview(
            pane,
            columns=("type", "size", "modified"),
            show="tree headings",
            selectmode="extended",
            style="Transfer.Treeview",
        )
        tree.heading("#0", text="Name", anchor="w")
        tree.heading("type", text="Type", anchor="w")
        tree.heading("size", text="Size", anchor="e")
        tree.heading("modified", text="Date modified", anchor="w")
        tree.column("#0", width=250, minwidth=120, anchor="w")
        tree.column("type", width=100, minwidth=75, anchor="w")
        tree.column("size", width=90, minwidth=70, anchor="e")
        tree.column("modified", width=130, minwidth=100, anchor="w")
        tree.tag_configure("folder", foreground="#8a5a00")
        tree.tag_configure("file", foreground="#202020")
        scrollbar = ttk.Scrollbar(pane, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.grid(row=2, column=0, sticky="nsew")
        scrollbar.grid(row=2, column=1, sticky="ns")

        self._panes[position]["tree"] = tree
        self._panes[position]["address"] = entry
        self._panes[position]["side_type"] = side_type
        self._panes[position]["serial"] = serial
        self._panes[position]["path_var"] = path_var
        for colname in ("#0", "type", "size", "modified"):
            tree.heading(colname, command=lambda c=colname, p=position: self._sort_by(p, c))
        tree.bind("<Double-Button-1>", lambda _event, p=position: self.enter_selected(p))
        tree.bind("<Button-1>", lambda _event, p=position: self._set_active(p), add="+")
        tree.bind("<FocusIn>", lambda _event, p=position: self._set_active(p), add="+")
        tree.bind("<Return>", lambda _event, p=position: self.enter_selected(p))
        tree.bind("<Button-3>", lambda event, p=position: self._show_context(event, p))
        return tree, entry

    def _set_pane(self, position, side_type, serial, title, path):
        pane = self._panes[position]
        self._listing_generation[position] += 1
        pane["side_type"] = side_type
        pane["serial"] = serial
        pane["title"] = title
        pane["frame"].configure(text=title)
        pane["path_var"].set(path)
        pane["items"] = []
        self._render_pane(position)

    def _apply_mode_panes(self):
        mode = self.transfer_mode.get()
        devs = self.app.devices
        labels = list(devs.keys())
        self._source_combo["values"] = labels
        self._dest_combo["values"] = labels
        if labels:
            if not self.source_serial_var.get() or self.source_serial_var.get() not in labels:
                self.source_serial_var.set(next((label for label in labels if devs[label] == self.serial), labels[0]))
            if not self.dest_serial_var.get() or self.dest_serial_var.get() not in labels:
                self.dest_serial_var.set(next((label for label in labels if devs[label] == self.serial), labels[0]) if mode != "HP → HP" else next((label for label in labels if label != self.source_serial_var.get()), ""))
        else:
            self.source_serial_var.set("")
            self.dest_serial_var.set("")

        def serial_of(label):
            return devs.get(label)

        if mode == "PC → HP":
            self._set_pane("left", "local", None, "PC Lokal", os.path.expanduser("~"))
            dst_label = self.dest_serial_var.get() or (labels[0] if labels else "")
            dst_serial = serial_of(dst_label)
            dst_name = dst_label if dst_label in devs else (dst_serial or "Android")
            self._set_pane("right", "android", dst_serial, dst_name, "/sdcard/")
        elif mode == "HP → PC":
            src_label = self.source_serial_var.get() or (labels[0] if labels else "")
            src_serial = serial_of(src_label)
            src_name = src_label if src_label in devs else (src_serial or "Android")
            self._set_pane("left", "android", src_serial, src_name, "/sdcard/")
            self._set_pane("right", "local", None, "PC Lokal", os.path.expanduser("~"))
        else:  # HP → HP
            src_label = self.source_serial_var.get()
            dst_label = self.dest_serial_var.get()
            src_serial = serial_of(src_label)
            dst_serial = serial_of(dst_label)
            if src_serial and dst_serial and src_serial != dst_serial:
                self._set_pane("left", "android", src_serial, src_label, "/sdcard/")
                self._set_pane("right", "android", dst_serial, dst_label, "/sdcard/")
            else:
                self._set_pane("left", "android", src_serial, "Pilih HP sumber", "/sdcard/")
                self._set_pane("right", "android", None, "Pilih HP tujuan berbeda", "/sdcard/")

    def change_mode(self):
        self._apply_mode_panes()
        self.refresh_pane("left")
        self.refresh_pane("right")

    def pane_context(self, position):
        pane = self._panes[position]
        return PaneContext(position, pane["side_type"], pane["path_var"].get(),
                           pane["serial"], pane["title"])

    def context_is_current(self, context):
        return self.pane_context(context.position) == context

    def refresh_context(self, context):
        if self.winfo_exists() and self.context_is_current(context):
            self.refresh_pane(context.position)

    def report_file_operation(self, context, message, error=False):
        if not self.winfo_exists():
            return
        self.status_var.set(message)
        if error:
            messagebox.showerror("Operasi gagal", message, parent=self)
        self.refresh_context(context)

    def _set_active(self, position):
        self.active_side = position

    def navigate(self, position):
        self.refresh_pane(position)

    def go_up_active(self, _event=None):
        if self.active_side == "left":
            self.up_left()
        else:
            self.up_right()
        return "break"

    def _selected_entries(self, position):
        if self._panes[position].get("listed_context") != self.pane_context(position):
            self.status_var.set("Refresh folder sebelum melakukan operasi file.")
            return []
        tree = self._panes[position]["tree"]
        entries = self._panes[position]["entries"]
        return [
            (tree.item(item, "text"), entries[tree.item(item, "text")])
            for item in tree.selection()
            if tree.item(item, "text") in entries
        ]

    def _format_size(self, size):
        value = float(size)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024 or unit == "TB":
                return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
            value /= 1024

    def _render_pane(self, position):
        pane = self._panes[position]
        tree = pane["tree"]
        if tree is None:
            return
        items = pane["items"]
        entries = pane["entries"]
        entries.clear()
        query = pane["search_var"].get().strip().casefold()
        filtered = [(name, info) for name, info in items
                    if not query or query in name.casefold()]

        column, descending = pane["sort"]
        if column == "name":
            key = lambda item: item[0].casefold()
        elif column == "type":
            key = lambda item: (item[1].get("type", "").casefold(), item[0].casefold())
        elif column == "size":
            key = lambda item: (item[1].get("size") or 0, item[0].casefold())
        else:
            key = lambda item: (item[1].get("modified") or "", item[0].casefold())
        filtered.sort(key=key, reverse=descending)

        tree.delete(*tree.get_children())
        for name, info in filtered:
            is_dir = info["is_dir"]
            if is_dir:
                size_text = ""
            else:
                size_text = self._format_size(info.get("size") or 0)
            tree.insert(
                "",
                "end",
                text=name,
                values=("Folder" if is_dir else info.get("type", "File"),
                        size_text, info.get("modified", "")),
                tags=("folder" if is_dir else "file",),
            )
            entries[name] = info

        path = pane["path_var"].get()
        shown = f"{len(filtered)} dari {len(items)} item(s)" if query else f"{len(items)} item(s)"
        self.status_var.set(f"{shown}    •    {path}")
        self._update_headings(tree, position)

    def _update_headings(self, tree, position):
        column, descending = self._panes[position]["sort"]
        arrow = " ▼" if descending else " ▲"
        for col, label in (("#0", "Name"), ("type", "Type"), ("size", "Size"),
                           ("modified", "Date modified")):
            tree.heading(col, text=label + (arrow if col == column else ""))

    def _sort_by(self, position, column):
        pane = self._panes[position]
        current, descending = pane["sort"]
        if current == column:
            pane["sort"] = (column, not descending)
        else:
            pane["sort"] = (column, False)
        self._render_pane(position)

    def _parse_ls_output(self, out):
        entries = []
        for line in out.splitlines():
            line = line.rstrip("\n")
            if not line or line.startswith("total "):
                continue
            parsed = self._parse_ls_line(line)
            if parsed is None:
                continue
            name, info = parsed
            try:
                validate_child_name(name)
            except ValueError:
                continue
            entries.append((name, info))
        return entries

    def _parse_ls_line(self, line):
        parts = line.split(None, 4)
        if len(parts) < 5:
            return None
        perms = parts[0]
        if len(perms) < 10:
            return None
        size_text, sep, remainder = parts[4].partition(" ")
        if not sep:
            return None
        try:
            size = int(size_text)
        except ValueError:
            return None
        remainder = remainder.lstrip()
        date_match = re.match(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s(.*)$", remainder)
        if date_match:
            date_text = date_match.group(1)
            name = date_match.group(2)
        else:
            date_match = re.match(
                r"^([A-Z][a-z]{2} \d{1,2} \d{2}:\d{2})\s(.*)$", remainder)
            if date_match:
                try:
                    dt = datetime.datetime.strptime(
                        datetime.date.today().strftime("%Y") + " " + date_match.group(1),
                        "%Y %b %d %H:%M")
                    date_text = dt.strftime("%Y-%m-%d %H:%M")
                except ValueError:
                    return None
                name = date_match.group(2)
            else:
                date_match = re.match(
                    r"^([A-Z][a-z]{2} \d{1,2} \d{4})\s(.*)$", remainder)
                if not date_match:
                    return None
                try:
                    dt = datetime.datetime.strptime(date_match.group(1), "%b %d %Y")
                    date_text = dt.strftime("%Y-%m-%d") + " 00:00"
                except ValueError:
                    return None
                name = date_match.group(2)
        kind = perms[0]
        is_dir = kind == "d"
        if kind == "l":
            name = name.split(" -> ", 1)[0]
            item_type = "Link"
        elif is_dir:
            item_type = "Folder"
        else:
            extension = os.path.splitext(name)[1].lstrip(".").upper()
            item_type = (extension + " File") if extension else "File"
        return name, {
            "is_dir": is_dir,
            "size": size,
            "modified": date_text,
            "type": item_type,
        }


    def _refresh_mode_combos(self):
        devs = self.app.devices
        labels = list(devs)
        self._source_combo["values"] = labels
        self._dest_combo["values"] = labels
        for position, variable in (("left", self.source_serial_var), ("right", self.dest_serial_var)):
            pane = self._panes[position]
            if pane["side_type"] == "android":
                serial = pane["serial"]
                variable.set(next((label for label, value in devs.items() if value == serial), ""))
            elif variable.get() not in labels:
                variable.set("")

    def refresh_both(self, _event=None):
        self.refresh_pane("left")
        self.refresh_pane("right")
        self._refresh_mode_combos()
        return "break"

    def refresh_pane(self, position):
        pane = self._panes[position]
        if pane["side_type"] == "local":
            self._refresh_local_pane(position)
        else:
            self._refresh_android_pane(position)

    def _refresh_local_pane(self, position):
        pane = self._panes[position]
        path = os.path.abspath(os.path.expanduser(pane["path_var"].get()))
        pane["path_var"].set(path)
        context = self.pane_context(position)
        self._listing_generation[position] += 1
        generation = self._listing_generation[position]
        pane["items"] = []
        self._render_pane(position)

        def apply_result(items, error):
            if not self.winfo_exists() or generation != self._listing_generation[position] or not self.context_is_current(context):
                return
            self._panes[position]["items"] = items
            self._panes[position]["listed_context"] = context
            self._render_pane(position)
            if error:
                self.status_var.set(f"Tidak bisa membuka folder PC: {error}")

        def work():
            items, error = [], None
            try:
                with os.scandir(path) as entries:
                    for entry in entries:
                        try:
                            st = entry.stat(follow_symlinks=False)
                            is_dir = entry.is_dir()
                            ext = os.path.splitext(entry.name)[1].lstrip(".")
                            items.append((entry.name, {
                                "is_dir": is_dir, "size": 0 if is_dir else st.st_size,
                                "modified": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                                "type": "Folder" if is_dir else (ext.upper() + " File" if ext else "File")
                            }))
                        except OSError:
                            continue
            except OSError as e:
                error = str(e)
            self.app.ui(lambda: apply_result(items, error))
        self.app.bg(work)

    def _norm_android(self, path):
        path = (path or "").strip()
        if not path.startswith("/"):
            path = "/" + path.lstrip("/")
        parts = [p for p in path.split("/") if p]
        path = "/" + "/".join(parts) if parts else "/"
        return path

    def _refresh_android_pane(self, position):
        pane = self._panes[position]
        raw = pane["path_var"].get()
        path = self._norm_android(raw) if raw.strip() else "/sdcard/"
        if not path.endswith("/"):
            path += "/"
        pane["path_var"].set(path)
        context = self.pane_context(position)
        self._listing_generation[position] += 1
        generation = self._listing_generation[position]
        pane["items"] = []
        self._render_pane(position)
        if not context.serial:
            self.status_var.set("Pilih perangkat Android terlebih dahulu.")
            return

        def apply_result(rc, out, entries):
            if not self.winfo_exists():
                return
            if generation != self._listing_generation[position] or not self.context_is_current(context):
                return
            if rc != 0:
                self._remote_failed(position, rc, out, path)
            else:
                self._update_android_list(position, entries, path)

        def work():
            rc, out = self._adb_shell_rc(["ls", "-laL", path], timeout=25, serial=context.serial)
            entries = self._parse_ls_output(out) if rc == 0 else []
            self.app.ui(lambda: apply_result(rc, out, entries))
        self.app.bg(work)

    def _remote_failed(self, position, rc, out, path):
        detail = (out or "").strip()
        first = detail.splitlines()[0] if detail else f"adb shell ls gagal (kode {rc})"
        pane = self._panes[position]
        pane["items"] = []
        self._render_pane(position)
        self.status_var.set(f"Tidak bisa membuka {path}: {first[:200]}")
        self.app.log(f"Remote listing gagal ({rc}): {detail[:500]}")

    def _update_android_list(self, position, entries, path):
        pane = self._panes[position]
        pane["items"] = entries
        pane["listed_context"] = self.pane_context(position)
        pane["path_var"].set(path)
        self._render_pane(position)

    def _adb_shell_command(self, command, timeout=25, serial=None):
        if not serial:
            return 1, "ERROR: perangkat target belum ditentukan."
        return self.app.adb_result(["-s", serial, "shell", command], timeout=timeout)

    def _adb_shell_rc(self, parts, timeout=25, serial=None):
        command = " ".join(shlex.quote(str(p)) for p in parts)
        return self._adb_shell_command(command, timeout=timeout, serial=serial)

    def up_left(self):
        self.up_pane("left")

    def up_right(self):
        self.up_pane("right")

    def get_parent_path(self, path):
        path = (path or "").strip()
        if path.startswith("/"):
            clean = path.rstrip("/")
            if not clean or clean == "/sdcard":
                return "/sdcard/"
            parent = posixpath.dirname(clean)
            return parent + "/" if parent and not parent.endswith("/") else parent
        parent = os.path.dirname(path.rstrip("\\/"))
        if len(parent) == 2 and parent.endswith(":"):
            return parent + "\\"
        return parent if parent else path

    def up_pane(self, position):
        context = self.pane_context(position)
        if context.kind == "local":
            new_path = os.path.dirname(os.path.abspath(context.directory))
        else:
            current = posixpath.normpath(context.directory)
            new_path = current if current == "/sdcard" else (posixpath.dirname(current) or "/")
        self._panes[position]["path_var"].set(new_path)
        self.refresh_pane(position)


    def enter_selected(self, position):
        selected = self._selected_entries(position)
        if not selected or (not selected[0][1]["is_dir"] and selected[0][1].get("type") != "Link"):
            return "break"
        name = selected[0][0]
        pane = self._panes[position]
        if pane["side_type"] == "local":
            pane["path_var"].set(os.path.join(pane["path_var"].get(), name))
        else:
            base = self._norm_android(pane["path_var"].get())
            pane["path_var"].set(self._norm_android(posixpath.join(base, name)))
        self.refresh_pane(position)
        return "break"

    def mkdir_left(self):
        self.mkdir_pane("left")

    def mkdir_right(self):
        self.mkdir_pane("right")

    def mkdir_pane(self, position):
        context = self.pane_context(position)
        name = simpledialog.askstring("New folder", f"Nama folder di {context.title}:",
                                      parent=self)
        if name is None:
            return
        try:
            target = child_path(context, name.strip(), destructive=True)
        except ValueError as e:
            messagebox.showerror("Nama tidak valid", str(e), parent=self)
            return
        def work():
            try:
                if context.kind == "local":
                    os.mkdir(target)
                else:
                    rc, out = self._adb_shell_rc(["mkdir", target], timeout=30, serial=context.serial)
                    if rc:
                        raise RuntimeError(out)
            except Exception as e:
                self.app.ui(lambda m=str(e): self.report_file_operation(context, m, True))
            else:
                self.app.ui(lambda: self.report_file_operation(context, f"Folder dibuat: {target}"))
        self.app.bg(work)

    def copy_selected(self, _event=None):
        position = self.active_side
        selected = self._selected_entries(position)
        if not selected:
            self.status_var.set("Pilih file atau folder yang ingin disalin.")
            return "break"
        self.clipboard_side = position
        self.clipboard_context = self.pane_context(position)
        self.clipboard_items = [name for name, _info in selected]
        self.status_var.set(f"{len(selected)} item disalin dari {self.clipboard_context.title}.")
        return "break"

    def paste(self, _event=None):
        source = self.clipboard_context
        if not self.clipboard_items or source is None:
            self.status_var.set("Belum ada file atau folder yang disalin.")
            return "break"
        dst_pos = "right" if source.position == "left" else "left"
        self._transfer_between_panes(source.position, dst_pos,
                                     list(self.clipboard_items), source_context=source)
        return "break"

    def _transfer_between_panes(self, src_pos, dst_pos, files, source_context=None, destination_context=None, conflict_policy="abort", move=False):
        if self._transfer_busy:
            self.status_var.set("Transfer masih berjalan. Tunggu sampai selesai.")
            return False
        if not files:
            self.status_var.set("Pilih file atau folder terlebih dahulu.")
            return False
        source = source_context or self.pane_context(src_pos)
        destination = destination_context or self.pane_context(dst_pos)
        try:
            if source.kind == destination.kind and source.serial == destination.serial and source.directory == destination.directory:
                raise ValueError("Folder sumber dan tujuan sama.")
            source_paths = [child_path(source, name, destructive=move) for name in files]
            destination_paths = [child_path(destination, name, destructive=True) for name in files]
            if source.kind == "android":
                # All remote pulls use local staging; Windows names must be representable.
                for name in files:
                    validate_child_name(name, windows=True)
        except ValueError as e:
            messagebox.showerror("Transfer", str(e), parent=self)
            return False
        if move:
            conflict_policy = "abort"
        self._transfer_busy = True
        cancelled = threading.Event()
        self._cancel_transfer = cancelled
        label = f"{source.title} → {destination.title}: {len(files)} item"
        self.status_var.set(label)

        def batches(paths):
            # Bounded Win32 command lines; keep ADB batching for small-file transfers.
            batch, length = [], 0
            for path in paths:
                size = len(path) * 2 + 8
                if batch and (len(batch) >= 64 or length + size > 10000):
                    yield batch
                    batch, length = [], 0
                batch.append(path)
                length += size
            if batch:
                yield batch

        overwrite_targets = set()
        renamed_targets = set()

        def regular_file(context, path):
            if context.kind == "local":
                return os.path.isfile(path) and not os.path.islink(path)
            q = shlex.quote(path)
            rc, out = self._adb_shell_command(f'if [ -f {q} ] && [ ! -L {q} ]; then echo FILE; else echo OTHER; fi', serial=context.serial)
            return rc == 0 and out.strip() == "FILE"

        def check_destination(allow_skip=False):
            nonlocal source_paths, destination_paths, files
            if destination.kind == "local":
                if not os.path.isdir(destination.directory):
                    raise FileNotFoundError("Folder tujuan tidak tersedia.")
                conflicts = [p for p in destination_paths if os.path.lexists(p)]
            else:
                qdir = shlex.quote(destination.directory)
                rc, out = self._adb_shell_command(
                    f"if [ -d {qdir} ]; then echo READY; else echo MISSING; fi",
                    serial=destination.serial
                )
                if rc or out.strip() != "READY":
                    raise RuntimeError("Folder tujuan tidak tersedia atau perangkat offline.")
                conflicts = []
                for batch in batches(destination_paths):
                    quoted = " ".join(shlex.quote(path) for path in batch)
                    command = f"""for p in {quoted}; do if [ -e "$p" ] || [ -L "$p" ]; then printf '%s\\n' "$p"; fi; done"""
                    rc, out = self._adb_shell_command(command, serial=destination.serial)
                    if rc:
                        raise RuntimeError("Gagal memeriksa konflik di tujuan: " + out.strip())
                    conflicts.extend(line for line in out.splitlines() if line.strip())
            if conflicts and allow_skip and conflict_policy in ("rename", "overwrite"):
                for i,path in enumerate(destination_paths):
                    if path not in conflicts:
                        continue
                    if not regular_file(source, source_paths[i]) or not regular_file(destination, path):
                        raise FileExistsError("Konflik folder/link: pilih Skip atau folder lain. Tidak ada merge otomatis.")
                    if conflict_policy == "rename":
                        stem, ext = os.path.splitext(files[i])
                        new_name = f"{stem} (copy-{uuid.uuid4().hex[:6]}){ext}"
                        destination_paths[i] = child_path(destination, new_name, destructive=True)
                        renamed_targets.add(destination_paths[i])
                    else:
                        overwrite_targets.add(path)
                return check_destination()
            if overwrite_targets:
                for path in conflicts:
                    if path in overwrite_targets and not regular_file(destination, path):
                        raise FileExistsError("Target overwrite berubah menjadi folder/link.")
                conflicts = [p for p in conflicts if p not in overwrite_targets]
            if conflicts and allow_skip and conflict_policy == "skip":
                conflict_set = set(conflicts)
                keep = [i for i,p in enumerate(destination_paths) if p not in conflict_set]
                source_paths = [source_paths[i] for i in keep]
                destination_paths = [destination_paths[i] for i in keep]
                files = [files[i] for i in keep]
                return
            if conflicts:
                raise FileExistsError("Transfer dihentikan: file/folder tujuan sudah ada.\n" +
                                     "\n".join(conflicts[:8]) +
                                     "\nRename atau pilih folder tujuan lain. Tidak ada overwrite otomatis.")

        def progress_monitor(stop, measure, phase, total):
            last = 0
            last_time = time.monotonic()
            while not stop.wait(1.5):
                try:
                    current = measure()
                except Exception:
                    return
                if stop.is_set():
                    return
                now = time.monotonic()
                speed = max(0, current - last) / max(.001, now - last_time) if last else 0
                percent = min(99, int(current * 100 / total)) if total else None
                self.app.ui(lambda p=percent, n=current, v=speed, t=total, ph=phase:
                            self._update_progress(ph, p, n, t, v) if self._cancel_transfer is cancelled and self._transfer_busy else None)
                last, last_time = current, now

        def run_phase(serial, verb, paths, target, measure, phase, total):
            self.app.ui(lambda: self._start_progress(phase, total))
            stop = threading.Event()
            monitor = threading.Thread(target=progress_monitor, args=(stop, measure, phase, total), daemon=True)
            if total > 0:
                monitor.start()
            try:
                grouped = list(batches(paths))
                for batch in grouped:
                    if cancelled.is_set():
                        raise InterruptedError("Transfer dibatalkan")
                    result = self._run_transfer(["-s", serial, verb] + batch + [target], phase,
                                                report_progress=(total <= 0 and len(grouped) == 1))
                    if result:
                        self.app.ui(lambda text=result: self.app.log(text))
            finally:
                stop.set()
                if monitor.is_alive():
                    monitor.join(timeout=1)
        def work():
            import tempfile
            stage = None
            success = False
            message = ""
            try:
                check_destination(allow_skip=True)
                # Within one Android connection, reject aliases and descendants before staging.
                if source.kind == destination.kind == "android" and source.serial == destination.serial:
                    dst_dir = canonical_remote(self._adb_shell_command, destination.serial, destination.directory)
                    for original in source_paths:
                        src_real = canonical_remote(self._adb_shell_command, source.serial, original)
                        if dst_dir == src_real or dst_dir.startswith(src_real.rstrip("/") + "/"):
                            raise ValueError("Tujuan berada di dalam sumber.")
                    if canonical_remote(self._adb_shell_command, source.serial, source.directory) == dst_dir:
                        raise ValueError("Folder sumber dan tujuan sama.")
                before = []
                if move:
                    self.app.ui(lambda: self._start_progress("Move: verifikasi sumber (SHA-256)", 0))
                    before = [make_manifest(source, path, self._adb_shell_command, cancelled) for path in source_paths]
                if not files:
                    success = True
                    message = "Semua file dilewati karena sudah ada."
                    return
                if cancelled.is_set():
                    raise InterruptedError("Transfer dibatalkan")
                if source.kind == destination.kind == "local":
                    for path, dest in zip(source_paths, destination_paths):
                        if os.path.isdir(path):
                            try:
                                common = os.path.commonpath([os.path.realpath(path), os.path.realpath(dest)])
                            except ValueError:
                                common = None  # different Windows drives
                            if common == os.path.realpath(path):
                                raise ValueError("Tidak dapat menyalin folder ke dalam folder itu sendiri.")
                if source.kind == "local":
                    total = sum(self._local_size(path) for path in source_paths)
                    payload = source_paths
                else:
                    # For HP→PC, stage on destination drive; final moves do not copy twice.
                    stage = tempfile.mkdtemp(prefix=".mirror_transfer_", 
                                             dir=destination.directory if destination.kind == "local" else None)
                    payload = [os.path.join(stage, name) for name in files]
                    # ADB du output is approximate: keep progress labelled approximate.
                    total = self._remote_size(source_paths, serial=source.serial)
                    run_phase(source.serial, "pull", source_paths, stage,
                              lambda: sum(self._local_size(path, allow_missing=True) for path in payload),
                              label + " (pull)", total)
                    if any(not os.path.lexists(path) for path in payload):
                        raise RuntimeError("Hasil pull tidak lengkap.")
                    total = sum(self._local_size(path) for path in payload)
                if cancelled.is_set():
                    raise InterruptedError("Transfer dibatalkan")
                if destination.kind == "android":
                    # Recheck after pull to prevent stale overwrite decisions.
                    check_destination()
                    special = [(path,dest) for path,dest in zip(payload,destination_paths)
                               if dest in renamed_targets or dest in overwrite_targets]
                    normal = [(path,dest) for path,dest in zip(payload,destination_paths)
                              if dest not in renamed_targets and dest not in overwrite_targets]
                    if normal:
                        normal_paths = [p for p,_ in normal]
                        normal_dest = [d for _,d in normal]
                        normal_total = sum(self._local_size(p) for p in normal_paths)
                        run_phase(destination.serial, "push", normal_paths, destination.directory,
                                  lambda: self._remote_size(normal_dest, serial=destination.serial,allow_missing=True),
                                  label + " (push)", normal_total)
                    for path,dest in special:
                        if cancelled.is_set():raise InterruptedError("Transfer dibatalkan")
                        temp_remote = posixpath.join(destination.directory, ".mirror_" + uuid.uuid4().hex + ".part")
                        qtemp,qdest = shlex.quote(temp_remote),shlex.quote(dest)
                        # Reserve an unused temporary path. Never delete an existing user file.
                        rc,out = self._adb_shell_command(f'if [ -e {qtemp} ] || [ -L {qtemp} ]; then echo EXISTS; else echo FREE; fi',serial=destination.serial)
                        if rc or out.strip() != "FREE":raise RuntimeError("Temporary path tidak aman.")
                        self.app.ui(lambda:self._start_progress(label+" (file khusus)",0))
                        created=False
                        try:
                            created=True
                            self._run_transfer(["-s",destination.serial,"push",path,temp_remote],label,report_progress=True)
                            if cancelled.is_set():raise InterruptedError("Transfer dibatalkan")
                            if dest in overwrite_targets:
                                cmd=f'if [ -f {qdest} ] && [ ! -L {qdest} ]; then mv -f {qtemp} {qdest}; else exit 1; fi'
                            else:
                                cmd=f'if [ -e {qdest} ] || [ -L {qdest} ]; then exit 1; else mv {qtemp} {qdest}; fi'
                            rc,out=self._adb_shell_command(cmd,serial=destination.serial,timeout=30)
                            if rc:raise RuntimeError("Commit file gagal: "+out)
                            created=False
                        finally:
                            if created:self._adb_shell_rc(["rm","-f",temp_remote],serial=destination.serial,timeout=10)
                else:
                    check_destination()
                    self.app.ui(lambda: self._start_progress(label, total))
                    for path, dest in zip(payload, destination_paths):
                        if cancelled.is_set():
                            raise InterruptedError("Transfer dibatalkan")
                        if dest in overwrite_targets:
                            if not regular_file(destination,dest):
                                raise FileExistsError("Target overwrite berubah.")
                            if stage is not None:
                                os.replace(path,dest)
                            else:
                                fd,tmp = tempfile.mkstemp(prefix=".mirror_",dir=destination.directory)
                                os.close(fd)
                                try:
                                    shutil.copy2(path,tmp)
                                    if cancelled.is_set():raise InterruptedError("Transfer dibatalkan")
                                    if not regular_file(destination,dest):raise FileExistsError("Target overwrite berubah.")
                                    os.replace(tmp,dest)
                                finally:
                                    if os.path.exists(tmp):os.unlink(tmp)
                        elif os.path.lexists(dest):
                            raise FileExistsError(f"Tujuan sudah ada: {dest}")
                        elif stage is not None:
                            os.rename(path, dest)
                        elif os.path.isdir(path) and not os.path.islink(path):
                            shutil.copytree(path, dest)
                        else:
                            shutil.copy2(path, dest)
                if move:
                    self.app.ui(lambda: self._start_progress("Move: verifikasi tujuan dan sumber (SHA-256)", 0))
                    for src_path, dest_path, expected in zip(source_paths, destination_paths, before):
                        check_cancel(cancelled)
                        actual = make_manifest(destination, dest_path, self._adb_shell_command, cancelled)
                        current = make_manifest(source, src_path, self._adb_shell_command, cancelled)
                        if actual != expected or current != expected:
                            raise RuntimeError("Verifikasi Move gagal. Sumber dipertahankan.")
                    check_cancel(cancelled)
                    # All items verified first. Once deletion starts, don't stop halfway on a cancel request.
                    removed = []
                    for path in source_paths:
                        try:
                            if source.kind == "local":
                                safe_local_path(path)
                                safe_local_delete(path)
                            else:
                                safe_remote_parent(self._adb_shell_command, source.serial, path)
                                rc, out = self._adb_shell_rc(["rm", "-rf", path], timeout=180, serial=source.serial)
                                if rc: raise RuntimeError(out)
                            removed.append(path)
                        except Exception as e:
                            raise RuntimeError(f"Move parsial: {len(removed)} sumber terhapus setelah verifikasi; lainnya periksa manual. {e}")
                    success = True
                    message = f"Selesai: {len(files)} item dipindahkan; SHA-256 cocok."
                else:
                    success = True
                    message = f"Selesai: {len(files)} item disalin."
            except InterruptedError:
                message = "Transfer dibatalkan; periksa file parsial di tujuan. File sumber tidak dihapus."
            except Exception as e:
                message = f"Transfer gagal: {e}. " + ("Periksa sumber dan tujuan sebelum mengulang Move." if move else "File asli tidak dihapus. Tujuan mungkin berisi hasil parsial.")
            finally:
                if stage is not None:
                    try:
                        shutil.rmtree(stage)
                    except OSError as e:
                        self.app.ui(lambda m=str(e), path=stage: self.app.log(f"Cleanup gagal: {path}: {m}"))
                self.app.ui(lambda: self._transfer_finished(destination, message, success))
        self.app.bg(work)
        return True

    def _transfer_finished(self, destination, message, success):
        self._transfer_busy = False
        if self.winfo_exists():
            self._finish_progress(message, success)
            self.refresh_context(destination)
        if not success:
            self.app.log(message)


    def _local_size(self, path, allow_missing=False):
        if os.path.isfile(path):
            return os.path.getsize(path)
        if not os.path.isdir(path):
            if allow_missing:
                return 0
            raise FileNotFoundError(path)

        total = 0

        def raise_walk_error(error):
            raise error

        for root, _dirs, files in os.walk(path, onerror=raise_walk_error):
            for name in files:
                total += os.path.getsize(os.path.join(root, name))
        return total

    def _remote_size(self, paths, serial, allow_missing=False):
        if not serial or len(paths) > 64:
            return 0  # Avoid heavy polling/command length for large batches.
        try:
            return self._remote_size_du(paths, serial, allow_missing)
        except Exception:
            pass
        try:
            return self._remote_size_ls(paths, serial, allow_missing)
        except Exception:
            pass
        return 0

    def _remote_size_du(self, paths, serial, allow_missing=False):
        command = "du -sk " + " ".join(shlex.quote(p) for p in paths)
        rc, out = self._adb_shell_command(command, timeout=12, serial=serial)
        sizes = []
        missing_path = False
        for line in out.splitlines():
            match = re.match(r"\s*(\d+)(?:\s|$)", line)
            if match:
                sizes.append(int(match.group(1)) * 1024)
            elif "no such file or directory" in line.lower():
                missing_path = True
            elif line.strip():
                raise ValueError(line.strip())

        if rc and not (allow_missing and missing_path):
            raise subprocess.CalledProcessError(rc, command, output=out, stderr="")
        if not allow_missing and len(sizes) < len(paths):
            raise ValueError("ADB tidak mengembalikan ukuran untuk semua file.")
        return sum(sizes)

    def _remote_size_ls(self, paths, serial, allow_missing=False):
        total = 0
        for p in paths:
            rc, out = self._adb_shell_rc(["ls", "-ld", p], timeout=12, serial=serial)
            if rc != 0:
                if allow_missing and ("no such file" in out.lower() or "not found" in out.lower()):
                    continue
                raise ValueError(out.strip() or f"ls gagal untuk {p}")
            line = ""
            for candidate in out.splitlines():
                if candidate.strip() and not candidate.startswith("total "):
                    line = candidate
                    break
            parts = line.split(None, 4)
            if len(parts) >= 5:
                try:
                    total += int(parts[4].split()[0])
                except ValueError:
                    if not allow_missing:
                        raise ValueError(f"Tidak bisa baca ukuran: {p}")
        return total

    def _start_progress(self, label, total_bytes=0):
        self.progress.stop()
        if total_bytes > 0:
            self.progress.configure(mode="determinate")
            self.progress["value"] = 0
            self.status_var.set(f"{label} (~0%)")
        else:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
            self.status_var.set(f"{label} (menghitung progres...)")

    def _update_progress(self, label, percent, transferred=None, total=None, speed=None):
        self.progress.stop()
        if percent is None:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
            self.status_var.set(f"{label} (progres ukuran tidak tersedia)")
            return
        self.progress.configure(mode="determinate")
        self.progress["value"] = percent
        details = [f"{label} (~{percent}%)"]
        if transferred is not None and total is not None:
            details.append(f"{self._format_size(transferred)} / {self._format_size(total)}")
        if speed is not None and speed > 0:
            details.append(f"{self._format_size(speed)}/s")
        self.status_var.set("    •    ".join(details))

    def _finish_progress(self, message, succeeded):
        self.progress.stop()
        self.progress.configure(mode="determinate")
        if succeeded:
            self.progress["value"] = 100
        self.status_var.set(message)

    def _run_transfer(self, args, label, report_progress=True):
        command = [self.app.adb_exe()] + args
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=NO_WINDOW,
            cwd=self.app.work_dir(),
        )
        messages = queue.Queue()
        output = []

        def read_output():
            line = []
            try:
                while True:
                    char = process.stdout.read(1)
                    if not char:
                        break
                    if char in ("\r", "\n"):
                        if line:
                            messages.put("".join(line))
                            line = []
                    else:
                        line.append(char)
                if line:
                    messages.put("".join(line))
            finally:
                messages.put(None)

        threading.Thread(target=read_output, daemon=True).start()
        last_activity = time.monotonic()
        reader_finished = False
        last_percent = -1
        while not reader_finished or process.poll() is None:
            cancel = getattr(self, "_cancel_transfer", None)
            if cancel is not None and cancel.is_set():
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                raise InterruptedError("Transfer dibatalkan")
            try:
                message = messages.get(timeout=0.1)
            except queue.Empty:
                if time.monotonic() - last_activity >= 600:
                    process.kill()
                    process.wait()
                    raise subprocess.TimeoutExpired(command, 600, output="\n".join(output))
                continue
            last_activity = time.monotonic()
            if message is None:
                reader_finished = True
                continue
            match = re.search(r"(?<!\d)(\d{1,3})%", message)
            if match:
                percent = min(100, int(match.group(1)))
                if report_progress and percent != last_percent:
                    last_percent = percent
                    self.app.ui(lambda percent=percent: self._update_progress(label, percent))
            else:
                output.append(message)

        return_code = process.wait()
        result = "\n".join(output).strip()
        if return_code:
            raise subprocess.CalledProcessError(
                return_code, command, output=result, stderr="")
        return result

    def transfer(self):
        selected = self._selected_entries("left")
        if not selected:
            self.status_var.set("Pilih file di panel kiri (sumber).")
            return
        if self.transfer_mode.get() == "HP → HP":
            src = self._panes["left"]["serial"]
            dst = self._panes["right"]["serial"]
            if not src or not dst or src == dst:
                messagebox.showerror("Mode HP → HP", "Sumber dan tujuan harus dua perangkat HP yang berbeda.")
                return
        self._transfer_between_panes("left", "right", [name for name, _info in selected])

    def _cleanup_temp(self, temp_dir):
        try:
            shutil.rmtree(temp_dir, ignore_errors=True)
        except Exception:
            pass

    def go_remote_path(self, path):
        target = self.active_side
        if self._panes[target]["side_type"] != "android":
            target = next((p for p in ("left", "right") if self._panes[p]["side_type"] == "android"), None)
        if target is None:
            self.status_var.set("Tidak ada panel Android.")
            return
        pane = self._panes[target]
        pane["path_var"].set(self._norm_android(path))
        self.active_side = target
        self.refresh_pane(target)

    def _show_context(self, event, side):
        self.active_side = side
        tree = self._panes[side]["tree"]
        if tree is not None:
            row = tree.identify_row(event.y)
            if row:
                tree.selection_set(row)
            else:
                tree.focus_set()
        try:
            self.ctx_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.ctx_menu.grab_release()
        return "break"

    def _ctx_new_folder(self):
        self.mkdir_pane(self.active_side)

    def _ctx_rename(self):
        context = self.pane_context(self.active_side)
        selected = self._selected_entries(context.position)
        if not selected:
            self.status_var.set("Pilih item yang mau diganti nama.")
            return
        name, _ = selected[0]
        new_name = simpledialog.askstring("Rename", f"[{context.title}] Ganti nama '{name}':",
                                          parent=self)
        if new_name is None:
            return
        try:
            src = child_path(context, name, destructive=True)
            dst = child_path(context, new_name.strip(), destructive=True)
            if src == dst:
                return
        except ValueError as e:
            messagebox.showerror("Rename", str(e), parent=self)
            return
        def work():
            try:
                if context.kind == "local":
                    if os.path.lexists(dst):
                        raise FileExistsError("Nama tujuan sudah digunakan.")
                    os.rename(src, dst)
                else:
                    q = shlex.quote(dst)
                    check = f"if [ -e {q} ] || [ -L {q} ]; then echo EXISTS; else echo FREE; fi"
                    rc, out = self._adb_shell_command(check, serial=context.serial)
                    if rc or out.strip() != "FREE":
                        raise RuntimeError("Nama tujuan sudah ada atau tidak dapat diperiksa: " + out.strip())
                    rc, out = self._adb_shell_rc(["mv", src, dst], timeout=30, serial=context.serial)
                    if rc:
                        raise RuntimeError(out)
            except Exception as e:
                self.app.ui(lambda m=str(e): self.report_file_operation(context, m, True))
            else:
                self.app.ui(lambda: self.report_file_operation(context, f"Diganti: {name} → {new_name}"))
        self.app.bg(work)

    def _ctx_delete(self):
        context = self.pane_context(self.active_side)
        selected = self._selected_entries(context.position)
        if not selected:
            self.status_var.set("Pilih item yang mau dihapus.")
            return
        names = [name for name, _ in selected]
        try:
            paths = [child_path(context, name, destructive=True) for name in names]
        except ValueError as e:
            messagebox.showerror("Hapus", str(e), parent=self)
            return
        preview = "\n".join(names[:8]) + ("\n..." if len(names) > 8 else "")
        target = context.serial or "PC lokal"
        if not messagebox.askyesno(
            "Hapus permanen",
            f"Target: {context.title} ({target})\nFolder: {context.directory}\n\n"
            f"Hapus {len(paths)} item?\n{preview}\n\nTidak dapat dibatalkan.",
            default="no", icon="warning", parent=self
        ):
            return
        def work():
            errors = []
            for path in paths:
                try:
                    if context.kind == "local":
                        safe_local_delete(path)
                    else:
                        rc, out = self._adb_shell_rc(["rm", "-rf", path], timeout=60,
                                                     serial=context.serial)
                        if rc:
                            raise RuntimeError(out)
                except Exception as e:
                    errors.append(f"{path}: {e}")
            if errors:
                self.app.ui(lambda: self.report_file_operation(context, "\n".join(errors), True))
            else:
                self.app.ui(lambda: self.report_file_operation(context, f"Dihapus: {len(paths)} item"))
        self.app.bg(work)


# =====================================================================
# KELAS BARU: APP MANAGER WINDOW (daftar, launch, uninstall, install APK)
# =====================================================================
class AppManagerWindow(tk.Toplevel):
    def __init__(self, parent, app, serial):
        super().__init__(parent)
        self.app = app
        self.serial = serial
        self.title(f"App Manager - {serial}")
        self.geometry("900x600")
        self.minsize(700, 450)

        self.packages = {}  # package -> info dict
        self.filter_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Klik Refresh untuk memuat daftar app.")

        self.build_ui()
        self.bind("<Control-f>", lambda _e: self.search.focus_set())
        self.refresh()

    def build_ui(self):
        pad = {"padx": 12, "pady": 6}

        header = ttk.Frame(self, padding=(16, 10, 16, 4))
        header.pack(fill="x")
        ttk.Label(header, text="App Manager", font=("", 15, "bold")).pack(anchor="w")
        ttk.Label(header, text=f"Perangkat: {self.serial}").pack(anchor="w", pady=(2, 0))

        toolbar = ttk.Frame(self, padding=(12, 6))
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="Cari:").pack(side="left")
        self.search = ttk.Entry(toolbar, textvariable=self.filter_var, width=30)
        self.search.pack(side="left", padx=(4, 10))
        self.filter_var.trace_add("write", lambda *_: self.refresh_list())
        ttk.Button(toolbar, text="Refresh", command=self.refresh).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Install APK...", command=self.install_apk).pack(side="left", padx=2)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(toolbar, text="Launch", command=self.launch_selected).pack(side="right", padx=2)
        ttk.Button(toolbar, text="Force Stop", command=self.force_stop_selected).pack(side="right", padx=2)
        ttk.Button(toolbar, text="Uninstall", command=self.uninstall_selected).pack(side="right", padx=2)
        ttk.Button(toolbar, text="Clear Data", command=self.clear_data_selected).pack(side="right", padx=2)

        panes = ttk.Frame(self, padding=(12, 4, 12, 8))
        panes.pack(fill="both", expand=True)
        panes.columnconfigure(0, weight=1)
        panes.rowconfigure(0, weight=1)

        cols = ("package", "label")
        tree = ttk.Treeview(panes, columns=cols, show="tree headings", selectmode="extended")
        tree.heading("#0", text="No.", anchor="w")
        tree.heading("package", text="Package Name", anchor="w")
        tree.heading("label", text="App Label", anchor="w")
        tree.column("#0", width=50, minwidth=40, anchor="w")
        tree.column("package", width=260, minwidth=180, anchor="w")
        tree.column("label", width=260, minwidth=180, anchor="w")
        scrollbar = ttk.Scrollbar(panes, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree = tree

        footer = ttk.Frame(self, padding=(14, 4, 14, 8))
        footer.pack(fill="x")
        ttk.Separator(footer).pack(fill="x", pady=(0, 5))
        ttk.Label(footer, textvariable=self.status_var, anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Label(footer, text="Double-click: launch   •   Ctrl+A: pilih semua").pack(side="right", padx=(10, 0))

        tree.bind("<Double-Button-1>", lambda _e: self.launch_selected())
        tree.bind("<Return>", lambda _e: self.launch_selected())
        tree.bind("<Control-a>", lambda _e: (tree.selection_set(tree.get_children()), "break")[1])

    def refresh(self):
        def work():
            out = self.app.adb(["-s", self.serial, "shell", "pm", "list", "packages"])
            packages = {}
            for line in out.splitlines():
                line = line.strip()
                if line.startswith("package:"):
                    pkg = line[len("package:"):].strip()
                    packages[pkg] = {"label": pkg}
            self.packages = packages
            self.app.ui(self.refresh_list)
        self.app.bg(work)
        self.status_var.set("Memuat daftar app...")

    def refresh_list(self):
        self.tree.delete(*self.tree.get_children())
        q = self.filter_var.get().lower()
        items = []
        for idx, (pkg, info) in enumerate(sorted(self.packages.items()), start=1):
            if q and q not in pkg.lower() and q not in info.get("label", "").lower():
                continue
            items.append((idx, pkg, info.get("label", pkg)))
        for idx, pkg, label in items:
            self.tree.insert("", "end", iid=pkg, text=str(idx),
                             values=(pkg, label))
        self.status_var.set(f"{len(items)} app ditampilkan (total {len(self.packages)})")

    def _selected_packages(self):
        return list(self.tree.selection())

    def _run_shell(self, parts, success_msg, error_msg, confirmed_packages=None):
        packages = list(confirmed_packages if confirmed_packages is not None else self._selected_packages()[:1])
        if not packages:
            self.status_var.set("Pilih app terlebih dahulu.")
            return
        serial = self.serial
        if not serial or any(not re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", pkg) for pkg in packages):
            self.status_var.set("Perangkat atau package tidak valid.")
            return
        def work():
            for pkg in packages:
                command = [part.format(pkg=pkg) for part in parts]
                rc, out = self.app.adb_result(["-s", serial, "shell"] + command, timeout=30)
                failed = (rc != 0 or "failure" in out.lower() or "unknown package" in out.lower()
                          or (command[:2] == ["pm", "clear"] and out.strip() != "Success"))
                if failed:
                    self.app.ui(lambda m=out: messagebox.showerror("Gagal", f"{error_msg}\n{m}", parent=self))
                else:
                    self.app.ui(lambda p=pkg: self.status_var.set(success_msg.format(pkg=p)))
                    self.app.ui(lambda p=pkg: self.app.log(f"[{serial}] {success_msg.format(pkg=p)}"))
        self.app.bg(work)

    def launch_selected(self):
        pkgs = self._selected_packages()
        if not pkgs:
            self.status_var.set("Pilih app terlebih dahulu.")
            return
        pkg = pkgs[0]

        def work():
            out = self.app.adb(["-s", self.serial, "shell", "monkey", "-p", pkg, "-c",
                                "android.intent.category.LAUNCHER", "1"], timeout=30)
            if out.startswith("ERROR") or "Failure" in out or "Exception" in out:
                self.app.ui(lambda: messagebox.showerror("Gagal launch", out))
            else:
                self.app.ui(lambda: self.status_var.set(f"Meluncurkan {pkg}..."))
        self.app.bg(work)

    def force_stop_selected(self):
        self._run_shell(["am", "force-stop", "{pkg}"], "Berhenti: {pkg}", "Gagal force-stop")

    def clear_data_selected(self):
        packages = self._selected_packages()[:1]
        if not packages:
            self.status_var.set("Pilih app terlebih dahulu.")
            return
        if not messagebox.askyesno(
            "Konfirmasi Clear Data",
            f"Perangkat: {self.serial}\nAplikasi: {packages[0]}\n\n"
            "Data aplikasi lokal akan dihapus permanen. Lanjutkan?",
            icon="warning", default="no", parent=self
        ):
            return
        self._run_shell(["pm", "clear", "{pkg}"], "Data dibersihkan: {pkg}",
                        "Gagal clear data", confirmed_packages=packages)

    def uninstall_selected(self):
        pkgs = self._selected_packages()
        if not pkgs:
            self.status_var.set("Pilih app terlebih dahulu.")
            return
        pkg = pkgs[0]
        if not messagebox.askyesno("Uninstall", f"Perangkat: {self.serial}\nUninstall {pkg}?", default="no", icon="warning", parent=self):
            return

        def work():
            out = self.app.adb(["-s", self.serial, "uninstall", pkg], timeout=30)
            if "Success" in out:
                self.app.ui(lambda: self.status_var.set(f"Terhapus: {pkg}"))
                self.app.ui(lambda: self.app.log(f"[{self.serial}] Uninstall {pkg}"))
                self.app.ui(self.refresh)
            else:
                self.app.ui(lambda: messagebox.showerror("Gagal uninstall", out))
        self.app.bg(work)

    def install_apk(self):
        path = filedialog.askopenfilename(title="Pilih APK", filetypes=[("APK", "*.apk")])
        if not path:
            return

        def work():
            self.app.ui(lambda: self.status_var.set("Menginstall APK..."))
            out = self.app.adb(["-s", self.serial, "install", "-r", path], timeout=180)
            self.app.ui(lambda: self.app.log(f"adb install: {out}"))
            if "Success" in out:
                self.app.ui(lambda: self.status_var.set("APK terinstall."))
                self.app.ui(self.refresh)
        self.app.bg(work)


if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()