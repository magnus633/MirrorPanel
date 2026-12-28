"""Build MirrorPanel V3.2 into a portable Windows x64 single-file release."""
from pathlib import Path
from datetime import datetime
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import venv

ROOT=Path(__file__).resolve().parent
VERSION='3.2.0'
APP='MirrorPanel'
REQUIRED=('adb.exe','scrcpy.exe','scrcpy-server','AdbWinApi.dll','AdbWinUsbApi.dll','SDL3.dll','avcodec-63.dll','avformat-63.dll','avutil-61.dll','libusb-1.0.dll','swresample-7.dll','LICENSE.txt')

def windows_pe_machine(path):
    try:
        with Path(path).open('rb') as f:
            if f.read(2)!=b'MZ':return None
            f.seek(0x3c);offset=struct.unpack('<I',f.read(4))[0]
            if offset>16*1024*1024:return None
            f.seek(offset)
            if f.read(4)!=b'PE\0\0':return None
            return struct.unpack('<H',f.read(2))[0]
    except (OSError,struct.error):return None

def is_windows_x64_exe(path):
    return windows_pe_machine(path)==0x8664

def pyinstaller_command(python,dist,work,spec,source_root=ROOT):
    # PyInstaller resolves data source paths relative to the generated spec,
    # not necessarily to cwd. Spec is intentionally outside the source folder.
    # Keep paths absolute, as individual argv items (no shell or manual quotes).
    # The documented SOURCE:DEST syntax also handles Windows drive letters.
    source=source_root
    return [str(python),'-m','PyInstaller','--noconfirm','--clean','--windowed','--onefile','--noupx',
            '--name',APP,'--icon',str(source/'MirrorPanel.ico'),'--version-file',str(source/'version_info.txt'),
            '--distpath',str(dist),'--workpath',str(work),'--specpath',str(spec),'--paths',str(source),
            '--add-data',f"{source/'bin'}:bin",
            '--add-data',f"{source/'LICENSE_QR_ENCODER.txt'}:.",str(source/'mirrorpanel_entry.py')]

def verify_source_engine(engine):
    if not all((engine/f).is_file() for f in REQUIRED):
        raise RuntimeError('Incomplete source ADB/scrcpy engine files.')
    if windows_pe_machine(engine/'adb.exe') not in (0x14c,0x8664):
        raise RuntimeError('Invalid ADB Windows binary.')
    if not is_windows_x64_exe(engine/'scrcpy.exe'):
        raise RuntimeError('Invalid scrcpy x64 binary.')

def verify_exe(exe):
    if not is_windows_x64_exe(exe):
        raise RuntimeError('MirrorPanel.exe is missing or not a Windows x64 PE.')
    return exe

def log_run(args,log,env=None,check=True):
    print('  > '+subprocess.list2cmdline([str(a) for a in args]),flush=True)
    log.write('\n> '+subprocess.list2cmdline([str(a) for a in args])+'\n');log.flush()
    with subprocess.Popen([str(a) for a in args],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',env=env) as p:
        for line in p.stdout:
            # Keep build logs without hiding progress.
            print(line,end='',flush=True);log.write(line);log.flush()
        code=p.wait()
    if code and check:raise RuntimeError(f'Command failed (exit {code}): {args[1:3]}')
    return code

def main():
    if sys.platform!='win32' or struct.calcsize('P')!=8 or platform.machine().lower() not in ('amd64','x86_64'):
        print('Requires a Windows x64 PC and 64-bit Python 3.11.');return 1
    if sys.version_info[:2]!=(3,11):
        print('Use Python 3.11 x64 (the version already used by MirrorPanel).');return 1
    run_id=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    logs=ROOT/'build_logs';logs.mkdir(exist_ok=True);logfile=logs/f'build-{run_id}.txt'
    workroot=ROOT/'_build_work'/run_id;workroot.mkdir(parents=True)
    release=ROOT/'Release'/f'MirrorPanel_{VERSION}_{run_id}'
    env=dict(os.environ);env['PYTHONUTF8']='1';env['PYTHONIOENCODING']='utf-8';env['PIP_DISABLE_PIP_VERSION_CHECK']='1'
    try:
        with logfile.open('w',encoding='utf-8') as log:
            print('[1/6] Create isolated build environment (reuse installed Python packages).')
            venv_dir=ROOT/'_build_env';py=venv_dir/'Scripts'/'python.exe'
            if not py.is_file():venv.EnvBuilder(with_pip=True,system_site_packages=True).create(venv_dir)
            # Use packages already installed for the tested source whenever available.
            if log_run([py,'-c',"import PySide6; v=tuple(map(int,PySide6.__version__.split('.')[:2])); assert (6,8)<=v<(7,0)"],log,env,check=False):
                log_run([py,'-m','pip','install','-r','requirements.txt'],log,env)
            if log_run([py,'-c',"import PyInstaller; assert int(PyInstaller.__version__.split('.')[0])==6"],log,env,check=False):
                log_run([py,'-m','pip','install','PyInstaller>=6.8,<7'],log,env)
            print('[2/6] Run regression tests.')
            log_run([py,'-m','unittest','discover','-s','tests','-v'],log,env)
            print('[3/6] Build one-file Windows x64 EXE (absolute resource paths).')
            for resource in ('bin','MirrorPanel.ico','version_info.txt','LICENSE_QR_ENCODER.txt','mirrorpanel_entry.py','runtime_cache.py'):
                if not (ROOT/resource).exists():
                    raise RuntimeError('Missing resource in source folder: '+str(ROOT/resource))
            verify_source_engine(ROOT/'bin')
            dist=workroot/'dist';work=workroot/'work';spec=workroot/'spec';spec.mkdir()
            log_run(pyinstaller_command(py,dist,work,spec),log,env)
            print('[4/6] Verify PE executable, bundled binaries and application self-test.')
            exe=verify_exe(dist/(APP+'.exe'))
            if set(p.name for p in dist.iterdir())!={APP+'.exe'}:
                raise RuntimeError('Expected exactly one EXE in dist.')
            report=workroot/'frozen-self-test.json'
            # Run the actual EXE in packaging-only self-test mode on this Windows PC.
            result=subprocess.run([str(exe),'--self-test',str(report)],cwd=dist,timeout=180)
            if not report.is_file():raise RuntimeError('Frozen application did not produce a self-test report.')
            checks=json.loads(report.read_text(encoding='utf-8'))
            log.write('\nFrozen self-test:\n'+json.dumps(checks,indent=2)+'\n');log.flush()
            if result.returncode!=0 or checks.get('status')!='passed':raise RuntimeError('Frozen application self-test failed: '+str(checks.get('error','unknown')))
            print('[5/6] Copy verified standalone EXE to Release.')
            release.mkdir(parents=True,exist_ok=False)
            destination=release/(APP+'.exe')
            shutil.copy2(exe,destination)
            verify_exe(destination)
            print('[6/6] BUILD SUCCESS. One standalone Windows EXE.')
            log.write('\nSUCCESS: '+str(destination)+'\n')
        print('\nEXE:',destination)
        print('Copy only MirrorPanel.exe to use the app.')
        print('Runtime and settings are managed automatically in LocalAppData.')
        print('Build log:',logfile)
        try:os.startfile(str(release))
        except OSError:pass
        return 0
    except Exception as exc:
        with logfile.open('a',encoding='utf-8') as log:log.write('\nBUILD FAILED: '+str(exc)+'\n')
        print('\nBUILD FAILED:',exc)
        print('Send this log for troubleshooting:',logfile)
        return 1

if __name__=='__main__':sys.exit(main())
