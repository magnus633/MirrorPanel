"""Packaging entry point. Normal launch delegates to unchanged MirrorPanel V3.2."""
import json
from pathlib import Path
import subprocess
import sys
from runtime_cache import configure_frozen_runtime

def frozen_self_test(report_path):
    """Validate the built bundle without pairing, moving files, or running ADB devices."""
    results = {'status':'failed','checks':{}}
    try:
        cache_root=Path(report_path).resolve().parent/'self-test-runtime'
        cached=configure_frozen_runtime(cache_root)
        if cached is None:raise RuntimeError('Expected a frozen Windows application.')
        results['checks']['stable_engine_cache']=str(cached)
        from PySide6.QtWidgets import QApplication
        from unittest.mock import patch
        from qr_dialog import PairQrDialog
        from qr_pairing import new_ticket
        from floating_radial import Radial
        from qt_engine import Engine
        from v3_explorer import Window,FilePane
        import mirror_core as core
        app=QApplication(['MirrorPanel self-test'])
        engine=Engine()
        if engine.bin.resolve()!=cached.resolve():raise RuntimeError('Engine is not using stable runtime cache.')
        required=('adb.exe','scrcpy.exe','scrcpy-server','AdbWinApi.dll','AdbWinUsbApi.dll','SDL3.dll','avcodec-63.dll','avformat-63.dll','avutil-61.dll','libusb-1.0.dll','swresample-7.dll')
        missing=[name for name in required if not (engine.bin/name).is_file()]
        if missing:raise RuntimeError('Missing bundled engine files: '+', '.join(missing))
        results['checks']['engine_files']=list(required)
        for program,args in ((engine.adb_exe(),['version']),(engine.scrcpy_exe(),['--version'])):
            p=subprocess.run([program,*args],cwd=engine.work_dir(),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=15,creationflags=core.NO_WINDOW)
            if p.returncode:raise RuntimeError(Path(program).name+' version check failed: '+(p.stderr or p.stdout)[:500])
            results['checks'][Path(program).name]=(p.stdout or p.stderr).splitlines()[:3]
        # Construct the real window but disable discovery, global hotkey and folder requests during the check.
        with patch.object(Window,'refresh_devices'),patch.object(Window,'sync_global_hotkey'),patch.object(FilePane,'refresh'):
            win=Window()
            win.timer.stop();win.monitor.stop()
            if win.pages.count()!=4:raise RuntimeError('Unexpected MirrorPanel page count')
            results['checks']['main_window_pages']=win.pages.count()
            qr=PairQrDialog(win,new_ticket())
            pix=qr.qr.pixmap()
            if pix is None or pix.isNull():raise RuntimeError('QR widget could not render')
            results['checks']['qr_widget']=True
            qr.timer.stop();qr.close()
            radial=Radial(win,[(str(n),lambda:None) for n in range(6)])
            if len(radial.actions)!=6:raise RuntimeError('Radial action initialization failed')
            results['checks']['radial_actions']=len(radial.actions)
            radial.close()
            # Don't call normal closeEvent: self-test does not persist any settings.
            win.closing=True
            win.hide();win.deleteLater();app.processEvents()
        results['status']='passed'
    except Exception as exc:
        results['error']=f'{type(exc).__name__}: {exc}'
    Path(report_path).write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf-8')
    return 0 if results['status']=='passed' else 1

if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--self-test':
        sys.exit(frozen_self_test(sys.argv[2]))
    configure_frozen_runtime()
    from v3_explorer import main
    sys.exit(main())
