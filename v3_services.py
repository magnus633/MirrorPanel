"""Verified move, endpoint parsing and APK result helpers (stdlib only)."""
import hashlib
import os
import posixpath
import re
import shlex
import stat
from pathlib import Path

def endpoint(text, default_port=None):
    value = str(text).strip()
    if ":" not in value and default_port is not None:
        value += f":{default_port}"
    if not re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}", value):
        raise ValueError("Gunakan IP:port (contoh 192.168.1.10:37123).")
    if not 1 <= int(value.rsplit(":",1)[1]) <= 65535:
        raise ValueError("Port harus 1–65535.")
    return value

def apk_result(rc, output):
    if rc == 124:
        return "Timeout", "Waktu habis. Periksa apakah APK sudah terpasang sebelum mencoba ulang."
    if rc == 0 and re.search(r"^\s*Success\s*$", output, re.M):
        return "Berhasil", output
    return "Gagal", output or f"ADB keluar dengan kode {rc}."

def check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Transfer dibatalkan")

def safe_local_path(path):
    """Refuse reparse points/symlinks in any ancestor for destructive ops."""
    p = Path(os.path.abspath(path))
    if p.parent == p:
        raise ValueError("Root drive tidak boleh dipindah/dihapus.")
    for node in (p, *p.parents):
        st = node.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
            raise ValueError(f"Link/junction tidak didukung: {node}")
    return p

def local_manifest(path, cancel=None):
    base = safe_local_path(path)
    result = {}
    def walk(p, rel):
        check_cancel(cancel)
        st = p.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
            raise ValueError(f"Link/junction tidak didukung untuk Move: {p}")
        if stat.S_ISDIR(st.st_mode):
            result[rel] = ("D", "")
            for child in sorted(p.iterdir()):
                walk(child, child.name if rel == "." else rel+"/"+child.name)
        elif stat.S_ISREG(st.st_mode):
            h = hashlib.sha256()
            with p.open("rb") as f:
                while True:
                    check_cancel(cancel)
                    data=f.read(1024*1024)
                    if not data:break
                    h.update(data)
            result[rel] = ("F", h.hexdigest())
        else:
            raise ValueError(f"Jenis file tidak didukung: {p}")
    walk(base,".")
    return result

def canonical_remote(shell, serial, path):
    rc,out = shell("readlink -f "+shlex.quote(path), serial=serial, timeout=20)
    if rc or not out.startswith("/") or "\n" in out or "\r" in out:
        raise ValueError("Path Android tidak dapat diverifikasi: "+path)
    return posixpath.normpath(out)

def safe_remote_parent(shell, serial, path):
    # Standard Android shared internal or removable storage only. Refuse protected roots.
    parent = canonical_remote(shell, serial, posixpath.dirname(path))
    if not re.fullmatch(r"/storage/(?:emulated/[0-9]+|[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})(?:/[^\n\r]*)?", parent):
        raise ValueError("Operasi hanya di penyimpanan bersama Android: "+parent)
    return parent

REMOTE_FIND_SCRIPT = r'''
base=$1; shift
for p do
    case "$p" in
        "$base") rel=. ;;
        "$base"/*) rel=${p#"$base"/} ;;
        *) printf 'ERROR\0'; exit 1 ;;
    esac
    if [ -L "$p" ]; then printf 'ERROR\0'; exit 1
    elif [ -d "$p" ]; then printf 'D\0%s\0\0' "$rel"
    elif [ -f "$p" ]; then
        h=$(sha256sum < "$p") || { printf 'ERROR\0'; exit 1; }
        h=${h%% *}
        printf 'F\0%s\0%s\0' "$rel" "$h"
    else printf 'ERROR\0'; exit 1
    fi
done
'''

def remote_manifest_command(path):
    q=shlex.quote(path)
    return f"command -v sha256sum >/dev/null 2>&1 && find {q} -exec sh -c {shlex.quote(REMOTE_FIND_SCRIPT)} sh {q} {{}} + && printf 'END\\0'"

def parse_remote_manifest(out):
    parts=out.split("\0")
    if len(parts) < 5 or parts[-2:] != ["END",""] or (len(parts)-2)%3:
        raise ValueError("Manifest Android tidak lengkap.")
    result={}
    for i in range(0,len(parts)-2,3):
        kind,rel,digest=parts[i:i+3]
        if (kind not in ("D","F") or rel in result or not rel
            or rel.startswith("/") or "\ufffd" in rel or any(ord(c)<32 for c in rel)
            or (rel!="." and any(n in (".","..","") for n in rel.split("/")))
            or (kind=="D" and digest!="") or (kind=="F" and not re.fullmatch(r"[a-f0-9]{64}",digest))):
            raise ValueError("Manifest Android tidak valid; sumber dipertahankan.")
        result[rel]=(kind,digest)
    if "." not in result or any(result.get(posixpath.dirname(p) or ".") != ("D","") for p in result if p!="."):
        raise ValueError("Manifest Android tidak konsisten.")
    return result

def remote_manifest(shell, serial, path, cancel=None):
    check_cancel(cancel)
    safe_remote_parent(shell,serial,path)
    rc,out=shell(remote_manifest_command(path),serial=serial,timeout=1800)
    check_cancel(cancel)
    if rc:
        raise ValueError("Gagal memverifikasi hash Android: "+out[:200])
    return parse_remote_manifest(out)

def make_manifest(context, path, shell, cancel=None):
    return local_manifest(path,cancel) if context.kind=="local" else remote_manifest(shell,context.serial,path,cancel)
