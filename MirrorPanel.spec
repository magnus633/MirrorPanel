# -*- mode: python ; coding: utf-8 -*-
# One-file Windows build. ADB/scrcpy are located only in bundled bin/.
from pathlib import Path
import hashlib

a = Analysis(
    ['new mirror.py'],
    pathex=[],
    binaries=[],
    datas=[('bin', 'bin')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'pandas', 'matplotlib', 'scipy', 'cv2', 'torch', 'tensorflow',
              'PyQt5', 'PyQt6', 'PySide6', 'unittest', 'pydoc', 'pdb'],
    noarchive=False,
    optimize=0,
)
# PyInstaller may discover scrcpy DLLs twice, once in bin and once at root.
# Drop only an allowlisted exact duplicate (same byte digest) if nested copy exists.
ALLOW = {'sdl3.dll','avcodec-63.dll','avformat-63.dll','avutil-61.dll','libusb-1.0.dll','swresample-7.dll'}
entries = list(a.binaries) + list(a.datas)
nested = {}
for dest, src, kind in entries:
    name = dest.replace('\\', '/').lower()
    if name.startswith('bin/') and name.count('/') == 1:
        nested[name.split('/')[-1]] = src

def keep(entry):
    dest, src, kind = entry
    name = dest.replace('\\','/').lower()
    if '/' in name or name not in ALLOW or name not in nested:
        return True
    try:
        if hashlib.sha256(Path(src).read_bytes()).digest() == hashlib.sha256(Path(nested[name]).read_bytes()).digest():
            print('Dedup exact root DLL:', dest)
            return False
    except OSError:
        pass
    return True

a.binaries = [entry for entry in a.binaries if keep(entry)]
a.datas = [entry for entry in a.datas if keep(entry)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='MirrorPanel_V2.3_RC1',
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    runtime_tmpdir=None, console=False, disable_windowed_traceback=False,
    argv_emulation=False, target_arch=None, codesign_identity=None,
    entitlements_file=None,
)
