"""Qt-free backend. Reuses the tested RC1 transfer and scrcpy implementation."""
import os,sys,subprocess,threading,shlex
from pathlib import Path
import mirror_core as core
from v2_services import eta_text

class Value:
    def __init__(self,value):self.value=value
    def get(self):return self.value
    def set(self,v):self.value=v

class Engine:
    def __init__(self,ui=lambda fn:fn(),log=lambda msg:None):
        self.ui=ui;self.log=log
        self.bin=Path(core.resource_path('bin'))
        self.v={k:Value(v) for k,v in core.DEFAULTS.items()}
    def adb_exe(self):return str(self.bin/'adb.exe')
    def scrcpy_exe(self):return str(self.bin/'scrcpy.exe')
    def work_dir(self):return str(self.bin)
    def bg(self,fn):threading.Thread(target=fn,daemon=True).start()
    def adb_result(self,args,timeout=25):
        try:
            p=subprocess.run([self.adb_exe(),*args],cwd=self.work_dir(),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout,creationflags=core.NO_WINDOW)
            return p.returncode,(p.stdout+'\n'+p.stderr).strip()
        except subprocess.TimeoutExpired:return 124,'ADB timeout; status akhir perangkat perlu diperiksa.'
        except OSError as e:return 1,'ERROR: '+str(e)
    build_cmd=core.App.build_cmd
    def mirror_process(self,serial,options=None):
        previous=self.v
        if options is not None:self.v={k:Value(options.get(k,v)) for k,v in core.DEFAULTS.items()}
        try:cmd=self.build_cmd(serial,real=True)
        finally:self.v=previous
        env=dict(os.environ);env['ADB']=self.adb_exe()
        process=subprocess.Popen(cmd,cwd=self.work_dir(),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=core.NO_WINDOW)
        def reader():
            for line in process.stdout:
                if line.strip():self.ui(lambda msg=line.strip():self.log(msg))
            code=process.wait();self.ui(lambda:self.log(f'scrcpy berhenti ({code})'))
        self.bg(reader)
        return process
    def options(self):return {k:v.get() for k,v in self.v.items()}

class TransferAdapter:
    """RC1 worker invoked with immutable explicit PaneContexts instead of Tk widgets."""
    for _name in ('_transfer_between_panes','_local_size','_remote_size','_remote_size_du','_remote_size_ls',
                 '_run_transfer','_adb_shell_command','_adb_shell_rc','_parse_ls_output','_parse_ls_line'):
        locals()[_name]=getattr(core.FileTransferWindow,_name)
    del _name
    def __init__(self,app,status,progress,finished):
        self.app=app;self.status_var=Value('');self._transfer_busy=False
        self.status=status;self.progress=progress;self.finished=finished
    def start(self,src,dst,names,move=False,policy='abort'):
        if not names or self._transfer_busy:return False
        # Prevalidate before legacy validation (the latter displays Tk error dialogs).
        if (src.kind,src.serial,src.directory)==(dst.kind,dst.serial,dst.directory):raise ValueError('Sumber dan tujuan sama.')
        for name in names:
            core.child_path(src,name,destructive=move);core.child_path(dst,name,destructive=True)
            if src.kind=='android':core.validate_child_name(name,windows=True)
        return self._transfer_between_panes(src.position,dst.position,list(names),source_context=src,destination_context=dst,conflict_policy=policy,move=move)
    def _start_progress(self,label,total_bytes=0):self.progress(label,0 if total_bytes else None,None,None,None)
    def _update_progress(self,label,percent,transferred=None,total=None,speed=None):
        if self._transfer_busy:self.progress(label,percent,transferred,total,speed)
    def _transfer_finished(self,destination,message,success):
        self._transfer_busy=False;self.finished(message,success)
    def cancel(self):
        if self._transfer_busy:self._cancel_transfer.set()
    def list_remote(self,serial,path):
        rc,out=self._adb_shell_rc(['ls','-laL',path],serial=serial)
        if rc:raise RuntimeError(out)
        return self._parse_ls_output(out)
