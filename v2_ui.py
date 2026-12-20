"""MirrorPanel V2.3 — responsive desktop shell over the tested RC1 engine."""
import os, re, json, time, queue, threading, tkinter as tk
from v3_services import endpoint, apk_result, safe_local_path, safe_remote_parent
from pathlib import Path
from tkinter import ttk, messagebox, simpledialog, filedialog
from dataclasses import replace
import mirror_core as core
from v2_services import (TransferJob, read_json, write_json, append_history, parse_battery,
                         parse_free_storage, eta_text, is_network_serial, reconnect_delay, package_name_ok)

DARK = dict(bg="#101824", panel="#192536", side="#131E2D", border="#324156",
            text="#F0F5FC", muted="#A5B6CB", accent="#178F8C", hover="#237E80",
            danger="#A9404F", input="#0E1723", selected="#22566A")
LIGHT = dict(bg="#F0F4F7", panel="#FFFFFF", side="#E2EBF2", border="#C9D5DF",
             text="#172C3C", muted="#526A7C", accent="#087D78", hover="#006A65",
             danger="#A63747", input="#FFFFFF", selected="#C4E8E6")

def paint(root, light=False):
    c = LIGHT if light else DARK
    root.configure(bg=c["bg"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Segoe UI", 10), background=c["bg"], foreground=c["text"],
                    bordercolor=c["border"], focuscolor=c["accent"])
    for name,bg in (("TFrame","bg"),("Panel.TFrame","panel"),("Sidebar.TFrame","side")):
        style.configure(name, background=c[bg])
    for name,bg,color,size,bold in [
        ("TLabel","bg","text",10,False),("Title.TLabel","bg","text",22,True),
        ("Subtitle.TLabel","bg","muted",10,False),("Panel.TLabel","panel","text",10,False),
        ("PanelTitle.TLabel","panel","text",13,True),("Metric.TLabel","panel","text",24,True),
        ("Muted.Panel.TLabel","panel","muted",10,False),("Brand.TLabel","side","text",17,True),
        ("NavInfo.TLabel","side","muted",9,False)]:
        style.configure(name, background=c[bg], foreground=c[color], font=("Segoe UI",size,"bold" if bold else "normal"))
    style.configure("TButton", background=c["panel"], foreground=c["text"], padding=(11,7), borderwidth=1)
    style.map("TButton", background=[("active",c["border"]),("disabled",c["bg"])],
              foreground=[("disabled",c["muted"])])
    style.configure("Primary.TButton", background=c["accent"], foreground="#FFFFFF", padding=(12,8), borderwidth=0)
    style.map("Primary.TButton", background=[("active",c["hover"])])
    style.configure("Danger.TButton", background=c["danger"], foreground="#FFFFFF", padding=(10,7))
    style.configure("Nav.TButton", background=c["side"], foreground=c["text"], padding=(13,10), anchor="w", borderwidth=0)
    style.map("Nav.TButton", background=[("active",c["border"])])
    style.configure("Active.Nav.TButton", background=c["selected"], foreground=c["text"], padding=(13,10), anchor="w", borderwidth=0)
    style.configure("TEntry", fieldbackground=c["input"], foreground=c["text"], insertcolor=c["text"], padding=5)
    style.configure("TCombobox", fieldbackground=c["input"], background=c["panel"], foreground=c["text"], arrowcolor=c["text"], padding=5)
    style.map("TCombobox", fieldbackground=[("readonly",c["input"])], foreground=[("readonly",c["text"])])
    root.option_add("*TCombobox*Listbox.background", c["panel"])
    root.option_add("*TCombobox*Listbox.foreground", c["text"])
    style.configure("TCheckbutton", background=c["bg"], foreground=c["text"])
    style.map("TCheckbutton", background=[("active",c["bg"])])
    style.configure("Treeview", background=c["panel"], fieldbackground=c["panel"], foreground=c["text"], rowheight=29, borderwidth=0)
    style.map("Treeview", background=[("selected",c["selected"])], foreground=[("selected",c["text"])])
    style.configure("Treeview.Heading", background=c["side"], foreground=c["text"], font=("Segoe UI",10,"bold"), padding=7)
    style.map("Treeview.Heading", background=[("active",c["border"]),("pressed",c["selected"])], foreground=[("active",c["text"]),("pressed",c["text"])])
    style.configure("Transfer.Treeview", rowheight=29)
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["border"], relief="solid")
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["text"], font=("Segoe UI",10,"bold"))
    style.configure("TNotebook", background=c["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", background=c["panel"], foreground=c["text"], padding=(10,7))
    style.map("TNotebook.Tab", background=[("selected",c["selected"])])
    style.configure("Horizontal.TProgressbar", troughcolor=c["input"], background=c["accent"], bordercolor=c["border"])
    style.configure("Vertical.TScrollbar", background=c["panel"], troughcolor=c["bg"], arrowcolor=c["text"])
    style.configure("Horizontal.TScrollbar", background=c["panel"], troughcolor=c["bg"], arrowcolor=c["text"])
    return c

class FlowBar(ttk.Frame):
    """Equal-width grid that reflows at the actual available client width."""
    def __init__(self,parent,**kw):
        super().__init__(parent,**kw); self.children_list=[]; self._cols=0
        self.bind("<Configure>",self.reflow)
    def add(self,text,command,style="TButton"):
        w=ttk.Button(self,text=text,command=command,style=style)
        self.children_list.append(w)
        w.grid(row=len(self.children_list)-1,column=0,sticky="ew",padx=3,pady=3)
        self.after_idle(self.reflow)
        return w
    def reflow(self,event=None):
        if not self.children_list: return
        maxw=max(104,max(w.winfo_reqwidth()+6 for w in self.children_list))
        width=self.winfo_width()
        cols=max(1,min(len(self.children_list),width//maxw))
        if cols==self._cols:return
        for col in range(max(self._cols,cols)):
            self.columnconfigure(col,weight=1 if col<cols else 0,uniform="flow" if col<cols else "")
        self._cols=cols
        for i,w in enumerate(self.children_list):
            w.grid_configure(row=i//cols,column=i%cols,sticky="ew",padx=3,pady=3)

class ScrollPage(ttk.Frame):
    def __init__(self,parent,bg):
        super().__init__(parent)
        self.canvas=tk.Canvas(self,bg=bg,highlightthickness=0,bd=0)
        self.canvas.pack(side="left",fill="both",expand=True)
        scroll=ttk.Scrollbar(self,orient="vertical",command=self.canvas.yview)
        scroll.pack(side="right",fill="y")
        self.canvas.configure(yscrollcommand=scroll.set)
        self.inside=ttk.Frame(self.canvas,padding=(16,12,16,18))
        self.win=self.canvas.create_window((0,0),window=self.inside,anchor="nw")
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(self.win,width=e.width))
        self.inside.bind("<Configure>",lambda e:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<MouseWheel>",lambda e:self.canvas.yview_scroll(-int(e.delta/120),"units"))
    def set_bg(self,bg): self.canvas.configure(bg=bg)

def heading(p,title,subtitle=None):
    ttk.Label(p,text=title,style="Title.TLabel").pack(anchor="w",pady=(0,4))
    if subtitle: ttk.Label(p,text=subtitle,style="Subtitle.TLabel",wraplength=550).pack(anchor="w",pady=(0,12))

def section(p,title):
    f=ttk.Frame(p,style="Panel.TFrame",padding=13)
    f.pack(fill="x",pady=(0,10))
    ttk.Label(f,text=title,style="PanelTitle.TLabel").pack(anchor="w",pady=(0,7))
    return f

def buttons(p,items):
    bar=FlowBar(p);bar.pack(fill="x",pady=3)
    for item in items:bar.add(*item)
    return bar

def make_tree(parent,columns,widths,height=8):
    f=ttk.Frame(parent);f.pack(fill="both",expand=True)
    t=ttk.Treeview(f,columns=columns,show="headings",height=height,selectmode="extended")
    for name,width in zip(columns,widths):
        t.heading(name,text=name);t.column(name,width=width,minwidth=65,stretch=True)
    y=ttk.Scrollbar(f,orient="vertical",command=t.yview)
    x=ttk.Scrollbar(f,orient="horizontal",command=t.xview)
    t.configure(yscrollcommand=y.set,xscrollcommand=x.set)
    t.grid(row=0,column=0,sticky="nsew"); y.grid(row=0,column=1,sticky="ns")
    x.grid(row=1,column=0,sticky="ew");f.rowconfigure(0,weight=1);f.columnconfigure(0,weight=1)
    return t

class ModernApp(core.App):
    def __init__(self,root):
        self.ui_path=Path(core.APP_DIR)/"mirror_ui_settings.json"
        self.history_path=Path(core.APP_DIR)/"mirror_history.json"
        self.preferences=read_json(self.ui_path)
        self.aliases=self.preferences.get("aliases",{}) if isinstance(self.preferences.get("aliases"),dict) else {}
        self.groups=self.preferences.get("groups",{}) if isinstance(self.preferences.get("groups"),dict) else {}
        self.profiles=self.preferences.get("profiles",{}) if isinstance(self.preferences.get("profiles"),dict) else {}
        self.remembered=set(x for x in self.preferences.get("remembered",[]) if is_network_serial(x)) if isinstance(self.preferences.get("remembered",[]),list) else set()
        self._reconnect={};self._connecting=set();self.device_info={};self._info_pending=False;self._refresh_pending=False
        self._closing=False;self._engine_busy=False;self.file_windows={};self.manager_windows={};self.install_windows={};self._pair_busy=False
        super().__init__(root)
        root.geometry("1150x780"); root.minsize(800,560)
        root.after(4500,self.poll_devices)
    def find_scrcpy_dir(self):
        return core.resource_path("bin")
    def _sync_binary_paths(self):
        # BIN only. No external scrcpy install or UI folder selector.
        self._scrcpy_path=core.resource_path("bin/scrcpy.exe")
        self._adb_path=core.resource_path("bin/adb.exe")
        self._work_dir_path=os.path.dirname(self._scrcpy_path)
    def build_ui(self):
        self.theme_var=tk.StringVar(value="Light" if self.preferences.get("theme")=="Light" else "Dark")
        self.auto_var=tk.BooleanVar(value=bool(self.preferences.get("auto_refresh",True)))
        self.reconnect_var=tk.BooleanVar(value=bool(self.preferences.get("reconnect",False)))
        self.history_var=tk.BooleanVar(value=bool(self.preferences.get("history",False)))
        self.palette=paint(self.root,self.theme_var.get()=="Light")
        r=self.root
        top=ttk.Frame(r,padding=(14,9));top.pack(fill="x")
        ttk.Label(top,text="MirrorPanel",font=("Segoe UI",18,"bold")).pack(side="left")
        ttk.Label(top,text="2.3",style="Subtitle.TLabel").pack(side="left",padx=10)
        ttk.Button(top,text="Refresh",command=self.refresh).pack(side="right")
        ttk.Button(top,text="Wi-Fi ADB",command=self.wifi_pair).pack(side="right",padx=5)
        self.dev_combo=ttk.Combobox(top,textvariable=self.dev_var,state="readonly",width=30)
        self.dev_combo.pack(side="right",fill="x",expand=True,padx=(14,8))
        self.dev_status_var=tk.StringVar(value="Belum terhubung")
        ttk.Label(r,textvariable=self.status_var,style="Subtitle.TLabel",padding=(13,5)).pack(side="bottom",fill="x")
        ttk.Separator(r).pack(side="bottom",fill="x")
        body=ttk.Frame(r);body.pack(fill="both",expand=True)
        nav=ttk.Frame(body,style="Sidebar.TFrame",padding=(10,13),width=172); nav.pack(side="left",fill="y");nav.pack_propagate(False)
        ttk.Label(nav,text="PERANGKAT",style="NavInfo.TLabel").pack(anchor="w",padx=10,pady=(0,12))
        self.content=ttk.Frame(body);self.content.pack(side="left",fill="both",expand=True)
        self.pages={};self.nav_buttons={}
        for name in ("Dashboard","Perangkat","Mirroring","File Transfer","App Manager","History","Settings"):
            self.pages[name]=ScrollPage(self.content,self.palette["bg"])
            b=ttk.Button(nav,text=name,style="Nav.TButton",command=lambda key=name:self.show_page(key))
            b.pack(fill="x",pady=2);self.nav_buttons[name]=b
        ttk.Label(nav,text="USB / Wi-Fi ADB",style="NavInfo.TLabel",wraplength=145).pack(side="bottom",anchor="w",padx=8)
        self.make_dashboard(self.pages["Dashboard"].inside)
        self.make_devices(self.pages["Perangkat"].inside)
        self.make_mirroring(self.pages["Mirroring"].inside)
        self.make_transfer_page(self.pages["File Transfer"].inside)
        self.make_app_page(self.pages["App Manager"].inside)
        self.make_history(self.pages["History"].inside)
        self.make_settings(self.pages["Settings"].inside)
        self.show_page("Dashboard")
        r.bind_all("<MouseWheel>",self.scroll_active_page,add="+")
        self.dev_combo.bind("<<ComboboxSelected>>",lambda _e:self.select_in_table())
    def scroll_active_page(self,event):
        widget=event.widget
        if isinstance(widget,(ttk.Treeview,tk.Text,ttk.Combobox,ttk.Scrollbar,tk.Canvas)):
            return
        if widget.winfo_toplevel() is not self.root:
            return
        for page in self.pages.values():
            if page.winfo_ismapped():
                page.canvas.yview_scroll(-int(event.delta/120),"units")
                return "break"
    def show_page(self,key):
        for name,page in self.pages.items():
            page.pack_forget();self.nav_buttons[name].configure(style="Active.Nav.TButton" if name==key else "Nav.TButton")
        self.pages[key].pack(fill="both",expand=True)
        if key=="History": self.load_history()
        if key=="Perangkat": self.render_devices()
    def make_dashboard(self,p):
        heading(p,"Dashboard","Kelola Android, mirroring dan transfer file.")
        metrics=ttk.Frame(p);metrics.pack(fill="x",pady=(0,10))
        self.metrics={}
        for i,(key,title) in enumerate([("online","ONLINE"),("mirror","MIRRORING"),("transfer","TRANSFER AKTIF")]):
            metrics.columnconfigure(i,weight=1,uniform="metric")
            f=ttk.Frame(metrics,style="Panel.TFrame",padding=14);f.grid(row=0,column=i,sticky="nsew",padx=(0,7) if i<2 else 0)
            var=tk.StringVar(value="0");self.metrics[key]=var
            ttk.Label(f,text=title,style="Muted.Panel.TLabel").pack(anchor="w")
            ttk.Label(f,textvariable=var,style="Metric.TLabel").pack(anchor="w",pady=(3,0))
        f=section(p,"Aksi cepat")
        buttons(f,[("Mulai mirroring",self.start,"Primary.TButton"),("Stop HP terpilih",self.stop_selected),
                   ("File Transfer",self.open_file_manager),("App Manager",self.open_app_manager),
                   ("Screenshot",self.screenshot),("Install APK",self.install_apk)])
        f=section(p,"Perangkat terhubung")
        self.dashboard_tree=make_tree(f,("Nama perangkat","Koneksi","Status","Baterai"),(190,90,100,80),5)
        self.dashboard_tree.bind("<<TreeviewSelect>>",lambda e:self.use_table_selection(self.dashboard_tree))
        ttk.Label(p,textvariable=self.dev_status_var,style="Subtitle.TLabel").pack(anchor="w",pady=6)
        buttons(p,[("Detail perangkat",lambda:self.show_page("Perangkat")),("Panduan USB",self.usb_help)])
    def make_devices(self,p):
        heading(p,"Perangkat","Kelompok, koneksi, status dan informasi perangkat.")
        f=section(p,"Koneksi Wi-Fi")
        ttk.Label(f,text="Alamat IP:port koneksi (bukan port pairing)",style="Panel.TLabel").pack(anchor="w")
        ttk.Entry(f,textvariable=self.ip_var).pack(fill="x",pady=5)
        buttons(f,[("Connect",self.wifi_connect,"Primary.TButton"),("Pair IP + kode",self.wifi_pair),
                   ("USB → Wi-Fi",self.usb_to_wifi),("Disconnect HP terpilih",self.disconnect_selected),
                   ("Putus semua Wi-Fi",self.disconnect_all_wifi),("Panduan koneksi",self.usb_help)])
        f=section(p,"Daftar perangkat")
        self.device_tree=make_tree(f,("Nama / alias","Grup","Koneksi","Android","Baterai","Suhu","Storage bebas","Status"),(155,80,80,70,75,85,100,100),7)
        self.device_tree.bind("<<TreeviewSelect>>",lambda e:self.use_table_selection(self.device_tree))
        buttons(f,[("Refresh info",self.refresh_info,"Primary.TButton"),("Alias / grup",self.edit_alias),
                   ("Ingat Wi-Fi",self.remember_wifi),("Lupakan Wi-Fi",self.forget_wifi),
                   ("Start terpilih",self.start_selected_devices),("Stop terpilih",self.stop_selected_devices)])
        buttons(f,[("File Transfer",self.open_file_manager),("App Manager",self.open_app_manager)])
    def make_mirroring(self,p):
        heading(p,"Mirroring","Profil, kualitas video, kontrol perangkat dan rekaman.")
        f=section(p,"Kontrol sesi")
        buttons(f,[("Mulai mirroring",self.start,"Primary.TButton"),("Stop HP ini",self.stop_selected),
                   ("Stop semua",self.stop_all_confirm,"Danger.TButton"),("Screenshot",self.screenshot),
                   ("HP tidur",lambda:self.keyevent("223")),("HP bangun",lambda:self.keyevent("224")),
                   ("Folder output",self.open_output),("Shortcut",lambda:messagebox.showinfo("Shortcut scrcpy",core.SHORTCUTS,parent=self.root))])
        f=section(p,"Preset")
        self.preset_combo=ttk.Combobox(f,textvariable=self.preset_var,state="readonly")
        self.preset_combo.pack(fill="x",pady=5);self.refresh_presets()
        buttons(f,[("Terapkan",self.apply_preset),("Simpan preset",self.save_preset),("Hapus",self.delete_preset),
                   ("Simpan profil HP",self.save_device_profile),("Muat profil HP",self.load_device_profile)])
        f=section(p,"Pengaturan")
        # One vertical scroll page, no clipped horizontal tabs or hidden controls.
        self.make_options(f)
        f=section(p,"Command preview (lanjutan)")
        ttk.Entry(f,textvariable=self.preview_var,state="readonly").pack(fill="x",pady=5)
        buttons(f,[("Copy command",self.copy_preview),("Tips autentikasi",self.show_auth_tips)])
        self.start_btn=None
    def make_options(self,p):
        for title,opts in [
            ("Layar & jendela",[("turn_screen_off","Matikan layar HP (mirroring tetap tampil)"),("stay_awake","Stay awake"),("power_off_on_close","Matikan layar HP saat ditutup"),("disable_screensaver","Nonaktifkan screensaver PC"),("fullscreen","Fullscreen"),("always_on_top","Always on top"),("borderless","Tanpa border")]),
            ("Audio & kontrol",[("no_audio","Matikan audio"),("no_control","Hanya lihat, tanpa kontrol"),("show_touches","Tampilkan sentuhan"),("no_clipboard","Matikan sinkron clipboard otomatis")]),
            ("Recording & kamera",[("record","Rekam layar"),("no_playback","Rekam tanpa jendela"),("camera","Gunakan kamera HP (Android 12+)")])]:
            ttk.Label(p,text=title,style="PanelTitle.TLabel").pack(anchor="w",pady=(12,5))
            for key,name in opts:ttk.Checkbutton(p,text=name,variable=self.v[key]).pack(anchor="w",pady=2)
        fields=[
          ("window_title","Judul jendela",None),("orientation","Rotasi",list(core.ORIENTATIONS)),
          ("crop","Crop (lebar:tinggi:x:y)",None),("max_size","Resolusi maksimum",["0","480","720","1024","1280","1920"]),
          ("bitrate","Bitrate video (Mbps)",["2","4","8","12","16","24","32"]),("max_fps","FPS maksimum",["0","15","30","60","90","120"]),
          ("codec","Codec video",["h264","h265","av1"]),("audio_source","Sumber audio",["output","playback","mic"]),
          ("audio_bitrate","Bitrate audio (kbps)",["64","128","192","256"]),("keyboard","Mode keyboard",["sdk","uhid","aoa"]),
          ("mouse","Mode mouse",["sdk","uhid","aoa"]),("record_format","Format rekaman",["mp4","mkv"]),
          ("camera_facing","Posisi kamera",["back","front","external"]),("camera_size","Resolusi kamera",None),("extra","Argumen tambahan scrcpy",None)]
        for key,label,values in fields:
            row=ttk.Frame(p,style="Panel.TFrame");row.pack(fill="x",pady=3);row.columnconfigure(1,weight=1)
            ttk.Label(row,text=label,style="Panel.TLabel",width=25).grid(row=0,column=0,sticky="w")
            widget=ttk.Combobox(row,textvariable=self.v[key],values=values,width=14) if values else ttk.Entry(row,textvariable=self.v[key],width=14)
            widget.grid(row=0,column=1,sticky="ew",padx=(5,0))
    def make_transfer_page(self,p):
        heading(p,"File Transfer","Dual-pane file manager dengan antrean transfer per jendela.")
        f=section(p,"Buka file manager")
        ttk.Label(f,text="Pilih HP pada bar atas. Pilihan PC ↔ HP dan HP ↔ HP tersedia di jendela transfer.",style="Panel.TLabel",wraplength=520).pack(anchor="w")
        buttons(f,[("Buka File Transfer",self.open_file_manager,"Primary.TButton"),("Folder output",self.open_output)])
    def make_app_page(self,p):
        heading(p,"App Manager","Kelola APK, aplikasi sistem dan aplikasi pengguna.")
        f=section(p,"Aplikasi perangkat")
        buttons(f,[("Buka App Manager",self.open_app_manager,"Primary.TButton"),("Install APK",self.install_apk)])
    def make_history(self,p):
        heading(p,"History","Riwayat aktivitas lokal opsional, tanpa isi file atau pairing code.")
        self.history_tree=make_tree(p,("Waktu","Aktivitas","Perangkat","Status"),(155,165,150,90),13)
        buttons(p,[("Refresh",self.load_history),("Export JSON",self.export_history),("Clear history",self.clear_history)])
    def make_settings(self,p):
        heading(p,"Settings","Preferensi lokal dan status engine terbundel.")
        f=section(p,"Tampilan dan koneksi")
        ttk.Label(f,text="Tema",style="Panel.TLabel").pack(anchor="w")
        combo=ttk.Combobox(f,textvariable=self.theme_var,values=("Dark","Light"),state="readonly");combo.pack(fill="x",pady=4)
        combo.bind("<<ComboboxSelected>>",lambda _e:self.change_theme())
        for text,var in [("Refresh perangkat otomatis",self.auto_var),("Reconnect Wi-Fi perangkat yang diingat",self.reconnect_var),("Simpan riwayat aktivitas lokal",self.history_var)]:
            ttk.Checkbutton(f,text=text,variable=var,command=self.save_ui_preferences).pack(anchor="w",pady=4)
        f=section(p,"Folder output")
        ttk.Entry(f,textvariable=self.v["output_dir"]).pack(fill="x",pady=4)
        buttons(f,[("Pilih folder",self.pick_output),("Buka folder",self.open_output)])
        f=section(p,"Engine terbundel")
        self.engine_status=tk.StringVar(value="ADB dan scrcpy tersedia" if os.path.isfile(self.adb_exe()) and os.path.isfile(self.scrcpy_exe()) else "Engine bin tidak lengkap")
        ttk.Label(f,textvariable=self.engine_status,style="Panel.TLabel",wraplength=500).pack(anchor="w")
        buttons(f,[("Cek versi",self.engine_version),("Simpan konfigurasi",self.save_all)])
        f=section(p,"Konfigurasi")
        buttons(f,[("Export konfigurasi",self.export_config),("Import konfigurasi",self.import_config)])
        f=section(p,"Log sesi")
        self.logbox=tk.Text(f,height=12,wrap="word",state="disabled",font=("Consolas",9),
                             bg=self.palette["input"],fg=self.palette["text"],insertbackground=self.palette["text"],relief="flat")
        self.logbox.pack(fill="both",expand=True)
    def change_theme(self):
        self.palette=paint(self.root,self.theme_var.get()=="Light")
        for page in self.pages.values():page.set_bg(self.palette["bg"])
        self.logbox.configure(bg=self.palette["input"],fg=self.palette["text"],insertbackground=self.palette["text"])
        for w in list(self.file_windows.values()):
            if w.winfo_exists():w.apply_palette()
        self.save_ui_preferences()
    def save_ui_preferences(self):
        self.preferences.update({"theme":self.theme_var.get(),"auto_refresh":self.auto_var.get(),"reconnect":self.reconnect_var.get(),"history":self.history_var.get(),
                                 "aliases":self.aliases,"groups":self.groups,"profiles":self.profiles,"remembered":sorted(self.remembered)})
        try:write_json(self.ui_path,self.preferences)
        except OSError as e:self.status_var.set(f"Pengaturan gagal: {e}")
    def save_all(self):
        self.save_settings();self.save_ui_preferences();self.status_var.set("Pengaturan disimpan.")
    def export_config(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".json",filetypes=[("JSON","*.json")])
        if path:
            try:write_json(path,{"options":{k:v.get() for k,v in self.v.items()},"presets":self.presets})
            except OSError as e:messagebox.showerror("Export",str(e),parent=self.root)
    def import_config(self):
        path=filedialog.askopenfilename(parent=self.root,filetypes=[("JSON","*.json")])
        if not path:return
        data=read_json(path)
        if not isinstance(data.get("options"),dict):messagebox.showerror("Import","Format opsi tidak valid.",parent=self.root);return
        if not messagebox.askyesno("Import","Ganti pengaturan mirroring dengan konfigurasi ini?",parent=self.root,default="no"):return
        for key,val in data["options"].items():
            if key in self.v and isinstance(val,(str,int,bool)):self.set_var(key,val)
        if isinstance(data.get("presets"),dict):
            self.presets={k:v for k,v in data["presets"].items() if isinstance(v,dict)};self.refresh_presets()
        self.save_all()
    def engine_version(self):
        if self._engine_busy:return
        self._engine_busy=True
        def work():
            a=self.adb(["version"])
            try:
                import subprocess
                p=subprocess.run([self.scrcpy_exe(),"--version"],capture_output=True,text=True,timeout=10,creationflags=core.NO_WINDOW,cwd=self.work_dir())
                b=(p.stdout+p.stderr).splitlines()
            except Exception as e:b=[str(e)]
            self.ui(lambda:self.version_result(a,b))
        self.bg(work)
    def version_result(self,a,b):
        self._engine_busy=False
        self.engine_status.set((a.splitlines()[0] if a else "ADB tidak merespons")+" | "+(b[0] if b else "scrcpy tidak merespons"))
    def usb_help(self):
        messagebox.showinfo("Hubungkan HP","1. Aktifkan Developer options dan USB debugging pada HP.\n2. Hubungkan kabel USB data.\n3. Izinkan komputer di layar HP.\n4. Klik Refresh.\n\nUntuk Wi-Fi: gunakan Wireless Debugging, pairing code dan port yang tampil di HP; pilih Connect dengan port koneksi yang ditampilkan.",parent=self.root)
    def refresh(self):
        if self._refresh_pending:return
        if not os.path.isfile(self.adb_exe()):
            self.status_var.set("Engine ADB tidak ditemukan; ekstrak ZIP lengkap.");return
        self._refresh_pending=True
        super().refresh()
    def set_devices(self,out):
        self._refresh_pending=False
        old=set(self.device_states)
        super().set_devices(out)
        new=set(self.device_states)
        for serial in new-old:self.record_event("Device detected",serial,self.device_states.get(serial,""))
        for serial in old-new:self.record_event("Device disconnected",serial,"Offline")
        self.render_devices()
        if not out.startswith("ERROR"):
            self.maybe_reconnect()
    def _refresh_device_labels(self,selected_serial=None):
        super()._refresh_device_labels(selected_serial)
        if hasattr(self,"metrics"):self.render_devices()
    def render_devices(self):
        if not hasattr(self,"metrics"):return
        self.metrics["online"].set(str(len(self.devices)))
        self.metrics["mirror"].set(str(sum(p.poll() is None for p in self.procs.values())))
        self.metrics["transfer"].set(str(sum(getattr(w,"_transfer_busy",False) for w in self.file_windows.values() if w.winfo_exists())))
        known={serial:label.split("  [",1)[0] for label,serial in self.devices.items()}
        for tree in (self.dashboard_tree,self.device_tree):
            selection=tree.selection()
            tree.delete(*tree.get_children())
            for serial,state in self.device_states.items():
                info=self.device_info.get(serial,{})
                name=self.aliases.get(serial) or known.get(serial) or serial
                conn="Wi-Fi" if is_network_serial(serial) else "USB"
                status="Mirroring" if serial in self.procs and self.procs[serial].poll() is None else state
                if tree is self.dashboard_tree: vals=(name,conn,status,info.get("battery","—"))
                else: vals=(name,self.groups.get(serial,"—"),conn,info.get("android","—"),info.get("battery","—"),info.get("temperature","—"),info.get("storage","—"),status)
                tree.insert("","end",iid=serial,values=vals)
            for item in selection:
                if tree.exists(item):tree.selection_add(item)
    def use_table_selection(self,tree):
        selected=tree.selection()
        if not selected:return
        serial=selected[0]
        label=next((k for k,v in self.device_labels.items() if v==serial),None)
        if label and self.dev_var.get()!=label:self.dev_var.set(label)
    def select_in_table(self):
        serial=self.current_serial()
        if serial:
            for t in (self.dashboard_tree,self.device_tree):
                if t.exists(serial):t.selection_set(serial)
    def poll_devices(self):
        if self._closing:return
        try:
            if self.auto_var.get():self.refresh()
            if time.monotonic()-getattr(self,"_last_info",0)>30 and self.pages["Perangkat"].winfo_ismapped():self.refresh_info()
        finally:
            self.root.after(5000,self.poll_devices)
    def refresh_info(self):
        if self._info_pending:return
        serials=list(self.devices.values())
        self._info_pending=True;self._last_info=time.monotonic()
        def work():
            data={}
            for serial in serials:
                def shell(args):return self.adb(["-s",serial,"shell"]+args,timeout=8)
                battery,temp=parse_battery(shell(["dumpsys","battery"]))
                android=shell(["getprop","ro.build.version.release"])
                data[serial]={"android":android if not android.startswith("ERROR") else "—","battery":battery,"temperature":temp,"storage":parse_free_storage(shell(["df","-k","/sdcard"]))}
            self.ui(lambda:self.info_result(data))
        self.bg(work)
    def info_result(self,data):
        self._info_pending=False;self.device_info.update(data);self.render_devices()
    def edit_alias(self):
        serial=self.need_device()
        if not serial:return
        name=simpledialog.askstring("Alias","Nama perangkat",initialvalue=self.aliases.get(serial,""),parent=self.root)
        if name is None:return
        group=simpledialog.askstring("Grup","Grup perangkat (opsional)",initialvalue=self.groups.get(serial,""),parent=self.root)
        self.aliases[serial]=name.strip()[:80]
        if group is not None:self.groups[serial]=group.strip()[:80]
        self.save_ui_preferences();self.render_devices()
    def remember_wifi(self):
        serial=self.need_device()
        if not serial:return
        if not is_network_serial(serial):messagebox.showinfo("Wi-Fi","Pilih perangkat Wi-Fi yang sedang online.",parent=self.root);return
        if messagebox.askyesno("Ingat perangkat",f"Ingat endpoint {serial} untuk reconnect lokal?",parent=self.root):
            self.remembered.add(serial);self.save_ui_preferences()
    def forget_wifi(self):
        serial=self.current_serial()
        if not serial:
            serial=simpledialog.askstring("Lupakan endpoint","Endpoint yang diingat:",parent=self.root)
        if serial in self.remembered:self.remembered.discard(serial);self.save_ui_preferences()
    def maybe_reconnect(self):
        if not self.reconnect_var.get():return
        now=time.monotonic()
        for serial in self.remembered:
            if self.device_states.get(serial)=="device":
                self._reconnect.pop(serial,None);continue
            attempt,due=self._reconnect.get(serial,(0,0))
            if serial in self._connecting or attempt>=8 or now<due:continue
            self._connecting.add(serial);self._reconnect[serial]=(attempt+1,now+reconnect_delay(attempt))
            def work(target=serial):
                out=self.adb(["connect",target],timeout=12)
                self.ui(lambda:self.reconnect_result(target,out))
            self.bg(work)
    def reconnect_result(self,serial,out):
        self._connecting.discard(serial)
        self.status_var.set("Reconnect: "+out[:110])
    def disconnect_selected(self):
        serial=self.need_device()
        if not serial or not is_network_serial(serial):return
        self.remembered.discard(serial);self.save_ui_preferences()
        def work():
            self.adb(["disconnect",serial]);self.ui(self.refresh)
        self.bg(work)
    def disconnect_all_wifi(self):
        if messagebox.askyesno("Putus Wi-Fi","Putus seluruh koneksi Wi-Fi ADB? Auto reconnect akan dinonaktifkan.",parent=self.root,default="no"):
            self.reconnect_var.set(False);self.save_ui_preferences();self.wifi_disconnect()
    def build_cmd(self,serial=None,real=False):
        cmd=super().build_cmd(serial,real)
        if serial and self.aliases.get(serial) and not self.v["window_title"].get().strip():
            cmd.append("--window-title="+self.aliases[serial])
        return cmd
    def start(self):
        serial=self.current_serial()
        super().start()
        if serial in self.procs and self.procs[serial].poll() is None:self.record_event("Mirroring started",serial)
        self.render_devices()
    def stop_selected(self):
        serial=self.current_serial()
        if serial:self.stop_serial(serial)
    def stop_serial(self,serial):
        p=self.procs.get(serial)
        if p and p.poll() is None:
            try:p.terminate()
            except OSError as e:self.log(str(e))
            self.record_event("Stop mirroring",serial)
    def stop_all_confirm(self):
        if messagebox.askyesno("Stop semua","Hentikan sesi mirroring milik MirrorPanel?",parent=self.root,default="no"):self.stop()
    def stop_selected_devices(self):
        for serial in self.device_tree.selection():self.stop_serial(serial)
    def start_selected_devices(self):
        previous=self.dev_var.get()
        for serial in self.device_tree.selection():
            label=next((l for l,s in self.device_labels.items() if s==serial),None)
            if label and not (serial in self.procs and self.procs[serial].poll() is None):
                self.dev_var.set(label);self.start()
        self.dev_var.set(previous)
    def save_device_profile(self):
        serial=self.need_device()
        if serial:
            self.profiles[serial]={k:v.get() for k,v in self.v.items()};self.save_ui_preferences()
            self.status_var.set("Profil HP disimpan.")
    def load_device_profile(self):
        serial=self.need_device()
        if serial and serial in self.profiles:
            for k,v in self.profiles[serial].items():
                if k in self.v:self.set_var(k,v)
            self.status_var.set("Profil HP dimuat.")
        elif serial:messagebox.showinfo("Profil","Belum ada profil HP.",parent=self.root)
    def wifi_connect(self):
        try: addr=endpoint(self.ip_var.get(),5555)
        except ValueError as e:messagebox.showerror("Wi-Fi ADB",str(e),parent=self.root);return
        self.status_var.set("Menghubungkan "+addr+"…")
        def work():
            rc,out=self.adb_result(["connect",addr],timeout=30)
            self.ui(lambda:self.wifi_result(addr,rc,out))
        self.bg(work)
    def wifi_result(self,addr,rc,out):
        self.log("adb connect: "+out)
        ok=not rc and ("connected to" in out.lower()) and "failed" not in out.lower() and "unable" not in out.lower()
        self.status_var.set(("Tersambung: " if ok else "Koneksi gagal: ")+addr)
        if not ok:messagebox.showerror("Wi-Fi ADB",out or "Koneksi gagal.",parent=self.root)
        self.refresh()
    def wifi_pair(self):
        if self._pair_busy:
            messagebox.showinfo("Wi-Fi ADB","Pairing masih berjalan.",parent=self.root);return
        dialog=tk.Toplevel(self.root);dialog.title("Wireless ADB · Pair IP + kode")
        dialog.geometry("530x345");dialog.resizable(True,False);dialog.configure(bg=self.palette["bg"])
        p=ttk.Frame(dialog,padding=16);p.pack(fill="both",expand=True)
        ttk.Label(p,text="Pair perangkat tanpa kabel",style="PanelTitle.TLabel").pack(anchor="w")
        ttk.Label(p,text="HP: Developer options → Wireless debugging → Pair device with pairing code.",wraplength=460).pack(anchor="w",pady=7)
        a=tk.StringVar();c=tk.StringVar();d=tk.StringVar()
        for label,var,secret in [("IP:port pairing",a,False),("Kode pairing 6 digit",c,True),("IP:port koneksi (opsional, dari layar utama Wireless debugging)",d,False)]:
            ttk.Label(p,text=label,wraplength=460).pack(anchor="w",pady=(4,0))
            ttk.Entry(p,textvariable=var,show="*" if secret else "").pack(fill="x")
        ttk.Label(p,text="Port pairing dan port koneksi bisa berbeda. Tanpa port koneksi, ADB mencoba discovery otomatis.",wraplength=460,style="Subtitle.TLabel").pack(anchor="w",pady=5)
        def submit():
            try:
                addr=endpoint(a.get());code=c.get().strip()
                if not re.fullmatch(r"[0-9]{6}",code):raise ValueError("Kode harus 6 digit.")
                connect=endpoint(d.get()) if d.get().strip() else None
                if connect==addr:raise ValueError("Port koneksi jangan sama dengan port pairing.")
            except ValueError as e:messagebox.showerror("Pairing",str(e),parent=dialog);return
            self._pair_busy=True; c.set("");dialog.destroy()
            self.status_var.set("Pairing ADB…")
            def work():
                rc,out=self.adb_result(["pair",addr,code],timeout=45)
                out=out.replace(code,"[redacted]")
                success=not rc and "successfully paired" in out.lower()
                result=self.adb_result(["connect",connect],timeout=30) if success and connect else None
                self.ui(lambda:self.pair_result(success,out,connect,result))
            self.bg(work)
        ttk.Button(p,text="Pair & connect",style="Primary.TButton",command=submit).pack(fill="x",pady=5)
        dialog.bind("<Return>",lambda _e:submit())
    def pair_result(self,ok,out,connect,result):
        self._pair_busy=False;self.log("adb pair: "+out)
        if not ok:
            self.status_var.set("Pairing gagal.");messagebox.showerror("Pairing gagal",out or "Kode/IP tidak valid.",parent=self.root);return
        self.status_var.set("Pairing berhasil. Mencari perangkat…")
        if result is not None:self.ip_var.set(connect);self.wifi_result(connect,*result)
        else:
            self.refresh()
            messagebox.showinfo("Pairing berhasil","ADB mencoba auto-connect. Jika HP belum muncul, isi IP:port koneksi pada menu Perangkat lalu Connect.",parent=self.root)
    def install_apk(self):
        serial=self.need_device()
        if not serial:return
        files=filedialog.askopenfilenames(parent=self.root,title="Pilih APK",filetypes=[("APK","*.apk")])
        if files:self.launch_install(serial,files)
    def launch_install(self,serial,files,on_done=None):
        w=self.install_windows.get(serial)
        if w and w.winfo_exists() and w.running:
            w.show();messagebox.showinfo("APK","Instalasi untuk perangkat ini masih berjalan.",parent=w);return
        if w and w.winfo_exists():w.destroy()
        self.install_windows[serial]=InstallWindow(self.root,self,serial,tuple(files),on_done)
    def open_file_manager(self):
        serial=self.need_device()
        if not serial:return
        w=self.file_windows.get(serial)
        if w and w.winfo_exists():w.lift();return
        self.file_windows[serial]=ModernFileTransfer(self.root,self,serial)
    def open_app_manager(self):
        serial=self.need_device()
        if not serial:return
        w=self.manager_windows.get(serial)
        if w and w.winfo_exists():w.lift();return
        self.manager_windows[serial]=ModernAppManager(self.root,self,serial)
    def record_event(self,event,serial="",status="OK"):
        if not self.history_var.get():return
        try:append_history(self.history_path,event,self.aliases.get(serial,serial),status)
        except OSError:pass
    def load_history(self):
        self.history_tree.delete(*self.history_tree.get_children())
        for item in reversed(read_json(self.history_path).get("events",[])):
            if isinstance(item,dict):self.history_tree.insert("","end",values=tuple(item.get(k,"") for k in ("time","event","device","status")))
    def export_history(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".json",filetypes=[("JSON","*.json")])
        if path:
            try:write_json(path,read_json(self.history_path))
            except OSError as e:messagebox.showerror("Export",str(e),parent=self.root)
    def clear_history(self):
        if messagebox.askyesno("History","Hapus riwayat lokal?",default="no",parent=self.root):
            try:write_json(self.history_path,{"events":[]});self.load_history()
            except OSError as e:messagebox.showerror("History",str(e),parent=self.root)
    def on_close(self):
        if any(w.winfo_exists() and w.running for w in self.install_windows.values()):
            messagebox.showinfo("Instalasi aktif","Tunggu instalasi APK selesai.",parent=self.root);return
        if any(w.winfo_exists() and (w._transfer_busy or w._delete_busy or any(j.status=="Queued" for j in w.jobs)) for w in self.file_windows.values()):
            messagebox.showinfo("Transfer aktif","Selesaikan atau batalkan antrean transfer dulu.",parent=self.root);return
        self._closing=True;self.save_ui_preferences();super().on_close()


class InstallWindow(tk.Toplevel):
    """One non-modal, single-device installer; real completion codes, no fake percentage."""
    def __init__(self,parent,app,serial,files,on_done=None):
        super().__init__(parent); self.app=app;self.serial=serial;self.files=files
        self.on_done=on_done;self.running=True;self.results={};self.start_time=time.monotonic()
        self.title("MirrorPanel · Instalasi APK");self.geometry("710x385");self.minsize(450,285)
        self.configure(bg=app.palette["bg"]);self.protocol("WM_DELETE_WINDOW",self.hide)
        p=ttk.Frame(self,padding=12);p.pack(fill="both",expand=True)
        ttk.Label(p,text="Instalasi APK",style="Title.TLabel").pack(anchor="w")
        ttk.Label(p,text=f"Perangkat: {app.aliases.get(serial,serial)}").pack(anchor="w")
        self.tree=make_tree(p,("APK","Status","Durasi"),(300,125,80),5)
        for i,f in enumerate(files):self.tree.insert("","end",iid=str(i),values=(Path(f).name,"Menunggu","—"))
        self.tree.bind("<Double-Button-1>",lambda _e:self.detail())
        self.status=tk.StringVar(value="Menunggu…");self.elapsed=tk.StringVar(value="0:00")
        self.bar=ttk.Progressbar(p,mode="indeterminate");self.bar.pack(fill="x",pady=8);self.bar.start(15)
        ttk.Label(p,textvariable=self.status,wraplength=460).pack(fill="x")
        line=ttk.Frame(p);line.pack(fill="x",pady=6)
        ttk.Label(line,textvariable=self.elapsed).pack(side="left")
        ttk.Button(line,text="Detail",command=self.detail).pack(side="right")
        ttk.Button(line,text="Sembunyikan",command=self.hide).pack(side="right",padx=5)
        self.after(250,self.tick);self.after_idle(self.start)
    def show(self):self.deiconify();self.lift()
    def hide(self):
        if self.running:self.withdraw()
        else:self.destroy()
    def tick(self):
        elapsed=int(time.monotonic()-self.start_time)
        self.elapsed.set(f"Durasi {elapsed//60}:{elapsed%60:02d}")
        if self.running:self.after(250,self.tick)
    def start(self):
        def work():
            for i,path in enumerate(self.files):
                t=time.monotonic()
                self.app.ui(lambda i=i,path=path:self.begin(i,path))
                rc,out=self.app.adb_result(["-s",self.serial,"install","-r",path],timeout=1800)
                status,detail=apk_result(rc,out);duration=int(time.monotonic()-t)
                self.app.ui(lambda i=i,status=status,detail=detail,duration=duration:self.finish_item(i,status,detail,duration))
            self.app.ui(self.finish)
        self.app.bg(work)
    def begin(self,i,path):
        self.tree.set(str(i),"Status","Menginstal")
        self.status.set("Menginstal: "+Path(path).name)
    def finish_item(self,i,status,detail,duration):
        self.results[i]=(status,detail)
        self.tree.set(str(i),"Status",status);self.tree.set(str(i),"Durasi",f"{duration//60}:{duration%60:02d}")
        self.app.log(f"APK {Path(self.files[i]).name}: {status}: {detail}")
        self.app.record_event("Install APK",self.serial,status)
    def finish(self):
        self.running=False;self.bar.stop()
        ok=sum(s=="Berhasil" for s,_ in self.results.values())
        self.status.set(f"Selesai: {ok} berhasil · {len(self.files)-ok} gagal/timeout")
        self.bar.configure(mode="determinate",maximum=max(1,len(self.files)),value=len(self.files))
        self.show()
        if self.on_done:self.on_done()
    def detail(self):
        sel=self.tree.selection()
        if sel:
            i=int(sel[0]); status,detail=self.results.get(i,("Berjalan","Belum ada hasil akhir dari ADB."))
            messagebox.showinfo(Path(self.files[i]).name,status+"\n\n"+detail,parent=self)

class ModernFileTransfer(core.FileTransferWindow):
    def __init__(self,parent,app,serial):
        self.jobs=[];self.active_job=None;self.paused=False;self._delete_busy=False;self._retry_scheduled=False
        self.clipboard_move=False;self._stacked=None
        super().__init__(parent,app,serial)
        self.title("MirrorPanel · File Transfer");self.geometry("1050x680");self.minsize(590,500)
        self.apply_palette()
        # Global bindings in legacy core hijack text fields. Only the file lists handle file shortcuts.
        for seq in ("<Control-c>","<Control-C>","<Control-v>","<Control-V>","<F5>","<BackSpace>"):
            self.unbind(seq)
        for pos,tree in (("left",self.left_list),("right",self.right_list)):
            for seq,fn in (("<Control-c>",self.copy_selected),("<Control-C>",self.copy_selected),("<Control-x>",self.cut_selected),
                           ("<Control-X>",self.cut_selected),("<Control-v>",self.paste),("<Control-V>",self.paste),
                           ("<Delete>",self._ctx_delete),("<Control-Shift-n>",self._ctx_new_folder),("<Control-Shift-N>",self._ctx_new_folder),
                           ("<F5>",self.refresh_both),("<BackSpace>",self.go_up_active)):
                tree.bind(seq,lambda event,fn=fn,pos=pos:self.key_action(pos,fn))
            tree.bind("<Control-a>",lambda e,t=tree:(t.selection_set(t.get_children()),"break")[1])
        self.bind("<F5>",lambda _e:(self.refresh_both(),"break")[1])
        self.bind("<Control-Shift-N>",lambda _e:(self._ctx_new_folder(),"break")[1])
        self.ctx_menu.delete(0,"end")
        for label,fn,shortcut in (("Cut",self.cut_selected,"Ctrl+X"),("Copy",self.copy_selected,"Ctrl+C"),("Paste",self.paste,"Ctrl+V"),
                                  ("Move ke panel lain",self.move_to_other,""),("Salin ke panel lain",self.copy_to_other,""),
                                  ("Delete permanen",self._ctx_delete,"Delete"),("Rename…",self._ctx_rename,""),
                                  ("New folder",self._ctx_new_folder,"Ctrl+Shift+N"),("Refresh",self.refresh_both,"F5")):
            self.ctx_menu.add_command(label=label,command=fn,accelerator=shortcut)
        self.after_idle(self.reflow_panes)
    def key_action(self,pos,fn):
        self.active_side=pos;fn();return "break"
    def _show_context(self,event,side):
        self.active_side=side;tree=self._panes[side]["tree"];tree.focus_set()
        row=tree.identify_row(event.y)
        if row and row not in tree.selection():tree.selection_set(row)
        if not row:tree.selection_remove(*tree.selection())
        try:self.ctx_menu.tk_popup(event.x_root,event.y_root)
        finally:self.ctx_menu.grab_release()
        return "break"
    def apply_palette(self):
        p=self.app.palette;self.configure(bg=p["bg"])
        if hasattr(self,"queue_window"):self.queue_window.configure(bg=p["bg"])
        self.ctx_menu.configure(bg=p["panel"],fg=p["text"],activebackground=p["selected"],activeforeground=p["text"])
        for tree in (self.left_list,self.right_list):
            tree.tag_configure("folder",foreground="#63C9C3" if self.app.theme_var.get()=="Dark" else "#087D78")
            tree.tag_configure("file",foreground=p["text"])
    def build_ui(self):
        self.configure(bg=self.app.palette["bg"])
        container=ttk.Frame(self,padding=(10,8));container.pack(fill="both",expand=True)
        container.columnconfigure(0,weight=1);container.rowconfigure(3,weight=1)
        title=ttk.Frame(container);title.grid(row=0,column=0,sticky="ew",pady=(0,5))
        ttk.Label(title,text="File Transfer",style="Title.TLabel").pack(side="left")
        self.queue_button=ttk.Button(title,text="Proses transfer",command=self.show_queue);self.queue_button.pack(side="right")
        row=ttk.Frame(container);row.grid(row=1,column=0,sticky="ew",pady=2)
        ttk.Label(row,text="Mode").grid(row=0,column=0,sticky="w",padx=3)
        mode=ttk.Combobox(row,textvariable=self.transfer_mode,values=("PC → HP","HP → PC","HP → HP"),state="readonly",width=12)
        mode.grid(row=0,column=1,sticky="ew",padx=3);mode.bind("<<ComboboxSelected>>",lambda _e:self.change_mode())
        ttk.Label(row,text="Konflik").grid(row=0,column=2,sticky="w",padx=3)
        self.policy_var=tk.StringVar(value="Stop jika ada")
        conflict=ttk.Combobox(row,textvariable=self.policy_var,state="readonly",values=("Stop jika ada","Skip jika ada","Rename file","Overwrite file"),width=14)
        conflict.grid(row=0,column=3,sticky="ew",padx=3)
        row.columnconfigure(1,weight=1);row.columnconfigure(3,weight=1)
        row=ttk.Frame(container);row.grid(row=2,column=0,sticky="ew",pady=3);self.device_row=row
        self.source_label=ttk.Label(row,text="HP sumber");self.source_label.grid(row=0,column=0,sticky="w",padx=3)
        self._source_combo=ttk.Combobox(row,textvariable=self.source_serial_var,state="readonly",width=14)
        self._source_combo.grid(row=0,column=1,sticky="ew",padx=3)
        self.dest_label=ttk.Label(row,text="HP tujuan");self.dest_label.grid(row=0,column=2,sticky="w",padx=3)
        self._dest_combo=ttk.Combobox(row,textvariable=self.dest_serial_var,state="readonly",width=14)
        self._dest_combo.grid(row=0,column=3,sticky="ew",padx=3)
        for cb in (self._source_combo,self._dest_combo):cb.bind("<<ComboboxSelected>>",lambda _e:self.change_mode())
        row.columnconfigure(1,weight=1);row.columnconfigure(3,weight=1)
        self.pane_host=ttk.Frame(container);self.pane_host.grid(row=3,column=0,sticky="nsew",pady=(5,3))
        self.pane_host.columnconfigure(0,weight=1,uniform="panes");self.pane_host.columnconfigure(1,weight=1,uniform="panes");self.pane_host.rowconfigure(0,weight=1)
        self.left_list,self.left_address=self._build_pane(self.pane_host,"PC Lokal",self.local_path,self.up_left,self.mkdir_left,"left","local",None,compact=True)
        self.right_list,self.right_address=self._build_pane(self.pane_host,"Android",self.remote_path,self.up_right,self.mkdir_right,"right","android",self.serial,compact=True)
        for pos,t in (("left",self.left_list),("right",self.right_list)):
            f=self._panes[pos]["frame"];x=ttk.Scrollbar(f,orient="horizontal",command=t.xview);x.grid(row=3,column=0,sticky="ew")
            t.configure(xscrollcommand=x.set,height=3)
            t.column("#0",width=170,minwidth=100);t.column("type",width=65,minwidth=50)
            t.column("size",width=74,minwidth=65);t.column("modified",width=110,minwidth=80)
        self._apply_mode_panes();self.toggle_device_fields()
        self.clipboard_label=tk.StringVar(value="")
        ttk.Label(container,textvariable=self.clipboard_label,style="Subtitle.TLabel",wraplength=480).grid(row=4,column=0,sticky="ew")
        self.status_label=ttk.Label(container,textvariable=self.status_var,wraplength=480)
        self.status_label.grid(row=5,column=0,sticky="ew")
        self.pane_host.bind("<Configure>",self.reflow_panes)
        container.bind("<Configure>",lambda e:self.status_label.configure(wraplength=max(250,e.width-15)))
        self.build_queue()
    def toggle_device_fields(self):
        mode=self.transfer_mode.get()
        for widget,show in ((self.source_label,mode!="PC → HP"),(self._source_combo,mode!="PC → HP"),
                            (self.dest_label,mode!="HP → PC"),(self._dest_combo,mode!="HP → PC")):
            if show:widget.grid()
            else:widget.grid_remove()
        self.device_row.columnconfigure(1,weight=0 if mode=="PC → HP" else 1)
        self.device_row.columnconfigure(3,weight=0 if mode=="HP → PC" else 1)
    def change_mode(self):
        super().change_mode();self.toggle_device_fields()
    def reflow_panes(self,event=None):
        width=self.pane_host.winfo_width()
        if width<=1:return
        stack=width<760
        if stack!=self._stacked:
            self._stacked=stack
            left=self._panes["left"]["frame"];right=self._panes["right"]["frame"]
            left.grid_configure(row=0,column=0,padx=(0,0 if stack else 4),pady=(0,3 if stack else 0))
            right.grid_configure(row=1 if stack else 0,column=0 if stack else 1,padx=(0 if stack else 4,0),pady=(3 if stack else 0,0))
            self.pane_host.columnconfigure(1,weight=0 if stack else 1,uniform="" if stack else "panes")
            self.pane_host.rowconfigure(0,weight=1,uniform="stack" if stack else "")
            self.pane_host.rowconfigure(1,weight=1 if stack else 0,uniform="stack" if stack else "")
        for t in (self.left_list,self.right_list):
            t.configure(displaycolumns=("size","modified") if width<1100 and not stack else ("type","size","modified"))
    def build_queue(self):
        w=tk.Toplevel(self);self.queue_window=w;w.withdraw();w.title("MirrorPanel · Proses transfer")
        w.geometry("780x355");w.minsize(490,270);w.protocol("WM_DELETE_WINDOW",w.withdraw)
        f=ttk.Frame(w,padding=12);f.pack(fill="both",expand=True)
        ttk.Label(f,text="Proses transfer",style="Title.TLabel").pack(anchor="w")
        self.job_tree=make_tree(f,("Nama","Operasi","Status","Progress","Speed","ETA"),(205,70,100,75,80,65),5)
        self.job_tree.bind("<Double-Button-1>",lambda _e:self.job_details())
        bar=FlowBar(f);bar.pack(fill="x",pady=2)
        for item in (("Pause",self.pause_queue),("Lanjut",self.resume_queue),("Cancel",self.cancel_job,"Danger.TButton"),("Retry",self.retry_job),("Detail",self.job_details),("Bersihkan",self.clear_jobs)):
            bar.add(*item)
        self.progress=ttk.Progressbar(f,mode="determinate",maximum=100);self.progress.pack(fill="x",pady=5)
        self.queue_status=tk.StringVar(value="Belum ada transfer.")
        ttk.Label(f,textvariable=self.queue_status,wraplength=620).pack(fill="x")
    def show_queue(self):self.queue_window.deiconify();self.queue_window.lift()
    def remember_selection(self,move):
        selected=self._selected_entries(self.active_side)
        if not selected:self.status_var.set("Pilih file/folder.");return "break"
        self.clipboard_context=self.pane_context(self.active_side)
        self.clipboard_items=[n for n,_ in selected];self.clipboard_move=move
        verb="Cut" if move else "Copy"
        name=self.clipboard_items[0] if len(self.clipboard_items)==1 else f"{len(self.clipboard_items)} item"
        self.clipboard_label.set(f"{verb}: {name} · {self.clipboard_context.title}")
        return "break"
    def copy_selected(self,_event=None):return self.remember_selection(False)
    def cut_selected(self,_event=None):return self.remember_selection(True)
    def paste(self,_event=None):
        src=self.clipboard_context
        if not src or not self.clipboard_items:self.status_var.set("Clipboard file kosong.");return "break"
        dst=self.active_side
        # Preserve old quick paste across panels if focus is still in original directory.
        if self.pane_context(dst)==src:dst="right" if dst=="left" else "left"
        self._transfer_between_panes(src.position,dst,list(self.clipboard_items),source_context=src,move=self.clipboard_move)
        return "break"
    def move_to_other(self):self.quick_transfer(True)
    def copy_to_other(self):self.quick_transfer(False)
    def quick_transfer(self,move):
        selected=self._selected_entries(self.active_side)
        self._transfer_between_panes(self.active_side,"right" if self.active_side=="left" else "left",[n for n,_ in selected],move=move)
    def _transfer_between_panes(self,src_pos,dst_pos,files,source_context=None,move=False,**kwargs):
        if not files:return
        source=source_context or self.pane_context(src_pos);destination=self.pane_context(dst_pos)
        try:
            for name in files:core.child_path(source,name,destructive=move);core.child_path(destination,name,destructive=True)
            if source.kind==destination.kind and source.serial==destination.serial and source.directory==destination.directory:raise ValueError("Pilih tujuan berbeda.")
        except ValueError as e:messagebox.showerror("Transfer",str(e),parent=self);return
        policy={"Stop jika ada":"abort","Skip jika ada":"skip","Rename file":"rename","Overwrite file":"overwrite"}.get(self.policy_var.get(),"abort")
        if move:
            policy="abort"
            if not messagebox.askyesno("Move",f"Pindahkan {len(files)} item?\n{source.title}: {source.directory}\n→ {destination.title}: {destination.directory}\n\nSumber dihapus hanya setelah hash cocok. Bila nama bentrok, Move berhenti.",default="no",parent=self):return
        if policy=="overwrite" and not messagebox.askyesno("Overwrite file",f"Target: {destination.title}\nFolder: {destination.directory}\nIzinkan mengganti file reguler yang bentrok?",parent=self,default="no",icon="warning"):return
        job=TransferJob(source,destination,tuple(files),policy,move=move)
        self.jobs.append(job)
        if move and source==self.clipboard_context and tuple(self.clipboard_items)==job.files:
            self.clipboard_context=None;self.clipboard_items=[];self.clipboard_move=False;self.clipboard_label.set("")
        self.update_jobs();self.show_queue();self.run_next()
    def update_jobs(self):
        if not self.winfo_exists():return
        selected=self.job_tree.selection();self.job_tree.delete(*self.job_tree.get_children())
        for job in self.jobs:
            name=job.files[0] if len(job.files)==1 else f"{job.files[0]} +{len(job.files)-1}"
            self.job_tree.insert("","end",iid=job.id,values=(name,"Move" if job.move else "Copy",job.status,job.progress,job.speed,job.eta))
        for item in selected:
            if self.job_tree.exists(item):self.job_tree.selection_add(item)
        count=sum(j.status in ("Queued","Running") for j in self.jobs)
        self.queue_button.configure(text=f"Proses transfer ({count})" if count else "Proses transfer")
        self.app.render_devices()
    def any_operation(self,include_queue=False,exclude_self=False):
        return any(w.winfo_exists() and (not exclude_self or w is not self) and (w._transfer_busy or w._delete_busy or (include_queue and any(j.status=="Queued" for j in w.jobs))) for w in self.app.file_windows.values())
    def run_next(self):
        if self.paused or self._transfer_busy or self._delete_busy or self.active_job:return
        job=next((j for j in self.jobs if j.status=="Queued"),None)
        if job is None:return
        if self.any_operation(exclude_self=True):
            if not self._retry_scheduled:
                self._retry_scheduled=True;self.after(650,self.retry_run_next)
            return
        self.active_job=job;job.status="Running";self.update_jobs()
        accepted=core.FileTransferWindow._transfer_between_panes(self,job.source.position,job.destination.position,list(job.files),
                    source_context=job.source,destination_context=job.destination,conflict_policy=job.policy,move=job.move)
        if not accepted:
            job.status="Failed";job.message="Validasi gagal";self.active_job=None;self.update_jobs();self.after(100,self.run_next)
    def retry_run_next(self):
        self._retry_scheduled=False;self.run_next()
    def _start_progress(self,label,total_bytes=0):
        super()._start_progress(label,total_bytes)
        self.queue_status.set(label)
        if self.active_job:self.active_job.progress="0%" if total_bytes else "…";self.update_jobs()
    def _update_progress(self,label,percent,transferred=None,total=None,speed=None):
        if not self._transfer_busy or self.active_job is None:return
        super()._update_progress(label,percent,transferred,total,speed)
        self.queue_status.set(self.status_var.get())
        job=self.active_job;job.progress=f"~{percent}%" if percent is not None else "…"
        if speed and speed>0:job.speed=f"{self._format_size(speed)}/s";job.eta=eta_text(transferred,total,speed)
        self.update_jobs()
    def _transfer_finished(self,destination,message,success):
        super()._transfer_finished(destination,message,success);self.queue_status.set(message)
        if self.active_job:
            job=self.active_job;job.status="Completed" if success else ("Cancelled" if "dibatalkan" in message.lower() else "Failed")
            if not success and "sudah ada" in message.lower():job.status="Conflict"
            job.message=message
            if success:job.progress="100%";job.eta="0:00"
            self.app.record_event("Move" if job.move else "File transfer",destination.serial or job.source.serial or "PC",job.status)
            if job.move:self.refresh_context(job.source)
        self.active_job=None
        if self.winfo_exists():self.update_jobs();self.after(150,self.run_next)
    def job_details(self):
        selected=self.job_tree.selection();job=next((j for j in self.jobs if selected and j.id==selected[0]),None)
        if job:
            names="\n".join(job.files[:30])+("\n…" if len(job.files)>30 else "")
            messagebox.showinfo("Transfer detail",f"{job.status}\n{job.source.title}: {job.source.directory}\n→ {job.destination.title}: {job.destination.directory}\n\n{names}\n\n{job.message}",parent=self.queue_window)
    def pause_queue(self):self.paused=True;self.queue_status.set("Antrean dijeda setelah job aktif selesai.")
    def resume_queue(self):self.paused=False;self.run_next()
    def cancel_job(self):
        selected=set(self.job_tree.selection())
        if not selected and self.active_job:selected={self.active_job.id}
        if not selected:return
        if not messagebox.askyesno("Batalkan transfer","Batalkan job terpilih? Hasil parsial mungkin tertinggal. Move yang sudah memasuki tahap hapus sumber tidak dihentikan di tengah.",default="no",parent=self.queue_window):return
        for job in self.jobs:
            if job.id not in selected:continue
            if job.status=="Queued":job.status="Cancelled"
            if job is self.active_job:
                cancel=getattr(self,"_cancel_transfer",None)
                if cancel:cancel.set();self.queue_status.set("Membatalkan transfer…")
        self.update_jobs()
    def retry_job(self):
        selected=set(self.job_tree.selection());retry=[j for j in self.jobs if j.id in selected and j.status in ("Failed","Cancelled","Conflict")]
        if not retry:return
        if not messagebox.askyesno("Retry","Ulangi dari sumber asli? Periksa hasil parsial terlebih dahulu. Tujuan tidak ditimpa otomatis. Untuk Move, sumber dihapus setelah verifikasi.",parent=self.queue_window,default="no"):return
        for job in retry:
            self.jobs.append(TransferJob(job.source,job.destination,job.files,job.policy if job.policy!="overwrite" else "abort",move=job.move))
        self.update_jobs();self.run_next()
    def clear_jobs(self):self.jobs=[j for j in self.jobs if j.status in ("Queued","Running")];self.update_jobs()
    def _ctx_new_folder(self):
        if self.any_operation(include_queue=True):self.status_var.set("Tunggu antrean selesai.");return
        super()._ctx_new_folder()
    def _ctx_rename(self):
        if self.any_operation(include_queue=True):self.status_var.set("Tunggu antrean selesai.");return
        super()._ctx_rename()
    def _ctx_delete(self):
        if self.any_operation(include_queue=True):self.status_var.set("Tunggu antrean selesai sebelum menghapus.");return
        ctx=self.pane_context(self.active_side);selected=self._selected_entries(ctx.position)
        if not selected:self.status_var.set("Pilih file/folder yang mau dihapus.");return
        names=[n for n,_ in selected]
        try:paths=[core.child_path(ctx,n,destructive=True) for n in names]
        except ValueError as e:messagebox.showerror("Delete",str(e),parent=self);return
        if not messagebox.askyesno("Delete permanen",f"{ctx.title}\n{ctx.directory}\n\n"+"\n".join(names[:10])+f"\n\nHapus {len(names)} item secara permanen? Tidak masuk Recycle Bin.",parent=self,default="no",icon="warning"):return
        self._delete_busy=True;self.status_var.set("Menghapus…")
        def work():
            errors=[]
            for path in paths:
                try:
                    if ctx.kind=="local":safe_local_path(path);core.safe_local_delete(path)
                    else:
                        safe_remote_parent(self._adb_shell_command,ctx.serial,path)
                        rc,out=self._adb_shell_rc(["rm","-rf",path],timeout=180,serial=ctx.serial)
                        if rc:raise RuntimeError(out)
                except Exception as e:errors.append(f"{path}: {e}")
            self.app.ui(lambda:self.delete_done(ctx,len(paths),errors))
        self.app.bg(work)
    def delete_done(self,ctx,count,errors):
        self._delete_busy=False
        self.report_file_operation(ctx,("\n".join(errors) if errors else f"Dihapus: {count} item"),bool(errors));self.run_next()
    def close_transfer_window(self):
        if self._transfer_busy or self._delete_busy or any(j.status=="Queued" for j in self.jobs):
            messagebox.showinfo("Transfer aktif","Selesaikan atau batalkan antrean sebelum menutup.",parent=self);return
        self.destroy();self.app.render_devices()

class ModernAppManager(core.AppManagerWindow):
    def __init__(self,parent,app,serial):
        self._loading=False
        super().__init__(parent,app,serial)
        self.title("MirrorPanel · App Manager");self.geometry("1000x680");self.minsize(740,500)
        self.configure(bg=app.palette["bg"])
    def build_ui(self):
        p=ttk.Frame(self,padding=13);p.pack(fill="both",expand=True)
        heading(p,"App Manager",f"Perangkat: {self.app.aliases.get(self.serial,self.serial)}")
        self.scope=tk.StringVar(value="Semua")
        line=ttk.Frame(p);line.pack(fill="x",pady=4)
        ttk.Label(line,text="Cari package").grid(row=0,column=0,padx=(0,6))
        self.search=ttk.Entry(line,textvariable=self.filter_var);self.search.grid(row=0,column=1,sticky="ew")
        self.filter_var.trace_add("write",lambda *_:self.refresh_list())
        combo=ttk.Combobox(line,textvariable=self.scope,values=("Semua","Pengguna","Sistem"),state="readonly",width=12);combo.grid(row=0,column=2,padx=5)
        combo.bind("<<ComboboxSelected>>",lambda _e:self.refresh());line.columnconfigure(1,weight=1)
        buttons(p,[("Refresh",self.refresh),("Install APK",self.install_apk,"Primary.TButton"),("Launch",self.launch_selected),
                   ("Force Stop",self.force_stop_selected),("Clear Data",self.clear_data_selected,"Danger.TButton"),
                   ("Uninstall",self.uninstall_selected,"Danger.TButton"),("Detail versi",self.app_detail),("Export APK",self.export_apk),
                   ("Batch install",self.batch_install)])
        self.tree=make_tree(p,("Package","Versi","Jenis"),(310,140,110),13)
        self.tree.bind("<Double-Button-1>",lambda _e:self.launch_selected())
        self.tree.bind("<Return>",lambda _e:self.launch_selected())
        self.tree.bind("<Control-a>",lambda _e:(self.tree.selection_set(self.tree.get_children()),"break")[1])
        ttk.Label(p,textvariable=self.status_var,wraplength=650).pack(fill="x",pady=5)
    def refresh(self):
        if self._loading:return
        self._loading=True;scope=self.scope.get();serial=self.serial
        self.status_var.set("Memuat daftar aplikasi...")
        def work():
            args=["-s",serial,"shell","pm","list","packages"]
            types={"Pengguna":"-3","Sistem":"-s"}
            rc,out=self.app.adb_result(args+([types[scope]] if scope in types else []))
            packages={}
            if not rc:
                for line in out.splitlines():
                    if line.startswith("package:"):
                        pkg=line[8:].strip()
                        if package_name_ok(pkg):packages[pkg]={"label":pkg,"version":"—","kind":scope if scope!="Semua" else "—"}
            self.app.ui(lambda:self.finish_refresh(rc,out,packages))
        self.app.bg(work)
    def finish_refresh(self,rc,out,packages):
        if not self.winfo_exists():return
        self._loading=False
        if rc:self.status_var.set("Gagal membaca aplikasi: "+out[:140]);return
        self.packages=packages;self.refresh_list()
    def refresh_list(self):
        if not hasattr(self,"tree"):return
        q=self.filter_var.get().lower();self.tree.delete(*self.tree.get_children())
        for pkg,info in sorted(self.packages.items()):
            if q in pkg.lower():self.tree.insert("","end",iid=pkg,values=(pkg,info.get("version","—"),info.get("kind","—")))
        self.status_var.set(f"{len(self.tree.get_children())} aplikasi tampil · nama paket")
    def force_stop_selected(self):
        pkgs=self._selected_packages()
        if pkgs:self._run_shell(["am","force-stop","{pkg}"],"Berhenti: {pkg}","Gagal force-stop",confirmed_packages=pkgs)
    def clear_data_selected(self):
        pkgs=self._selected_packages()
        if not pkgs:return
        if not messagebox.askyesno("Clear Data", f"Perangkat: {self.serial}\nHapus data lokal {len(pkgs)} aplikasi?\n"+ "\n".join(pkgs[:8])+"\nTidak bisa dibatalkan.",parent=self,default="no",icon="warning"):return
        self._run_shell(["pm","clear","{pkg}"],"Data dibersihkan: {pkg}","Gagal Clear Data",confirmed_packages=pkgs)
    def uninstall_selected(self):
        pkgs=self._selected_packages()
        if not pkgs or any(not package_name_ok(p) for p in pkgs):return
        if not messagebox.askyesno("Uninstall",f"Perangkat: {self.serial}\nUninstall {len(pkgs)} aplikasi?\n"+"\n".join(pkgs[:8]),parent=self,default="no",icon="warning"):return
        def work():
            ok=0;failed=[]
            for pkg in pkgs:
                rc,out=self.app.adb_result(["-s",self.serial,"uninstall",pkg],timeout=30)
                if not rc and "Success" in out:ok+=1
                else:failed.append(pkg)
            self.app.ui(lambda:self.uninstall_result(ok,failed))
        self.app.bg(work)
    def uninstall_result(self,ok,failed):
        if not self.winfo_exists():return
        self.status_var.set(f"{ok} uninstall berhasil · {len(failed)} gagal")
        self.app.record_event("Uninstall APK",self.serial,f"{ok} OK / {len(failed)} gagal")
        if failed:messagebox.showwarning("Uninstall gagal","\n".join(failed[:15]),parent=self)
        self.refresh()
    def app_detail(self):
        selected=self._selected_packages()
        if not selected:return
        pkg=selected[0]
        if not package_name_ok(pkg):return
        def work():
            rc,out=self.app.adb_result(["-s",self.serial,"shell","dumpsys","package",pkg],timeout=25)
            fields={}
            for key in ("versionName","versionCode","firstInstallTime","lastUpdateTime"):
                match=re.search(r"\b"+key+r"=([^\r\n]+)",out)
                if match:fields[key]=match.group(1).strip()
            self.app.ui(lambda:self.detail_result(pkg,rc,fields))
        self.app.bg(work)
    def detail_result(self,pkg,rc,fields):
        if not self.winfo_exists():return
        if rc:messagebox.showerror("Detail","Gagal membaca informasi package.",parent=self);return
        if pkg in self.packages:self.packages[pkg]["version"]=fields.get("versionName","—");self.refresh_list()
        messagebox.showinfo("Detail",pkg+"\n"+"\n".join(f"{k}: {v}" for k,v in fields.items()),parent=self)
    def install_apk(self):
        files=filedialog.askopenfilenames(parent=self,title="Pilih APK",filetypes=[("APK","*.apk")])
        if files:self.app.launch_install(self.serial,files,lambda:self.refresh() if self.winfo_exists() else None)
    def batch_install(self):
        self.install_apk()
    def export_apk(self):
        pkgs=self._selected_packages()
        if not pkgs:return
        folder=filedialog.askdirectory(parent=self,title="Folder export APK")
        if not folder:return
        def work():
            results=[];failed=[]
            for pkg in pkgs:
                if not package_name_ok(pkg):continue
                rc,out=self.app.adb_result(["-s",self.serial,"shell","pm","path",pkg],timeout=20)
                paths=[x[8:].strip() for x in out.splitlines() if x.startswith("package:") and x[8:].strip().startswith("/")]
                if rc or not paths:failed.append(pkg);continue
                try:
                    dest=Path(folder)/(pkg+"_"+time.strftime("%Y%m%d_%H%M%S"))
                    dest.mkdir(exist_ok=False)
                    for remote in paths:
                        if not remote.lower().endswith(".apk"):raise RuntimeError("Bukan APK")
                        rc,_=self.app.adb_result(["-s",self.serial,"pull",remote,str(dest)],timeout=180)
                        if rc:raise RuntimeError("Pull gagal")
                    results.append(pkg)
                except Exception:failed.append(pkg)
            self.app.ui(lambda:self.export_result(results,failed))
        self.app.bg(work)
    def export_result(self,results,failed):
        if not self.winfo_exists():return
        self.status_var.set(f"Export {len(results)} paket; {len(failed)} gagal. Split APK disimpan terpisah.")
        self.app.record_event("APK export",self.serial,f"{len(results)} OK")
        if failed:messagebox.showwarning("Export sebagian gagal","\n".join(failed[:15]),parent=self)

def main():
    root=tk.Tk()
    ModernApp(root)
    root.mainloop()

if __name__=="__main__":main()
