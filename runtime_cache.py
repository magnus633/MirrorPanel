"""Runtime locations for the single-file frozen Windows app.

Qt remains in PyInstaller's temporary extraction. ADB/scrcpy need stable
paths because a server or mirror process can outlive the GUI.
"""
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile


def _digest(path):
    h = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _manifest(folder):
    return {p.relative_to(folder).as_posix(): _digest(p)
            for p in sorted(folder.rglob('*')) if p.is_file()}


def _matches(folder, manifest):
    try:
        return folder.is_dir() and _manifest(folder) == manifest
    except OSError:
        return False


def prepare_engine(source, root):
    source, root = Path(source), Path(root)
    files = _manifest(source)
    if not {'adb.exe', 'scrcpy.exe', 'scrcpy-server'}.issubset(files):
        raise RuntimeError('Embedded ADB/scrcpy files are missing.')
    # Content-addressed directories: don't overwrite running ADB/scrcpy.
    version = hashlib.sha256(repr(sorted(files.items())).encode()).hexdigest()[:24]
    root.mkdir(parents=True, exist_ok=True)
    primary = root / ('engine-' + version)
    for candidate in [primary, *sorted(root.glob(primary.name + '-*'))]:
        if _matches(candidate, files):
            return candidate
    # A unique staging directory avoids racing another running instance.
    staging = Path(tempfile.mkdtemp(prefix='.stage-', dir=root))
    try:
        for name in files:
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
        if not _matches(staging, files):
            raise RuntimeError('Engine cache validation failed.')
        try:
            staging.rename(primary)
            return primary
        except OSError:
            # Another process may have published it, or an older corrupt
            # version may still be in use. Never replace its files.
            if _matches(primary, files):
                return primary
            from uuid import uuid4
            fallback = root / (primary.name + '-' + uuid4().hex)
            staging.rename(fallback)
            return fallback
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def configure_frozen_runtime(data_root=None):
    if not getattr(sys, 'frozen', False) or not getattr(sys, '_MEIPASS', None):
        return None
    import mirror_core as core
    if data_root is None:
        local = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData' / 'Local')
        data_root = local / 'MirrorPanel'
    data_root = Path(data_root)
    settings = data_root / 'settings'
    settings.mkdir(parents=True, exist_ok=True)
    extracted = Path(sys._MEIPASS)
    engine = prepare_engine(extracted / 'bin', data_root / 'engines')
    # Preserve access to bundled license without a second shipped file.
    license_src = extracted / 'LICENSE_QR_ENCODER.txt'
    if not license_src.is_file():
        raise RuntimeError('Embedded QR license is missing.')
    license_dest = data_root / 'LICENSE_QR_ENCODER.txt'
    if not license_dest.is_file() or _digest(license_src) != _digest(license_dest):
        # Copy atomically; simultaneous launches must not interfere.
        fd, temporary = tempfile.mkstemp(prefix='.license-', dir=data_root)
        os.close(fd)
        try:
            shutil.copyfile(license_src, temporary)
            os.replace(temporary, license_dest)
        finally:
            Path(temporary).unlink(missing_ok=True)
    original = core.resource_path

    def runtime_resource(relative_path):
        name = os.fspath(relative_path).replace('\\', '/')
        if name == 'bin':
            return str(engine)
        if name.startswith('bin/'):
            return str(engine / name[4:])
        return original(relative_path)

    core.resource_path = runtime_resource
    core.APP_DIR = str(settings)
    core.SETTINGS_FILE = str(settings / 'mirror_settings.json')
    return engine
