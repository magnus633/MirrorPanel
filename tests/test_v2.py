"""New V2.2 tests: no hardware, real local dummy files, mocked ADB."""
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from types import SimpleNamespace
import tempfile
import v2_services as svc
import v2_ui as ui
import mirror_core as core
from test_regression import manager, pane, m

class V2Tests(unittest.TestCase):
    def test_battery_storage(self):
        self.assertEqual(svc.parse_battery("  level: 62\n  temperature: 315\n"),("62%","31.5 °C"))
        self.assertEqual(svc.parse_battery("ERROR"),("—","—"))
        self.assertEqual(svc.parse_free_storage("Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 10000000 5000000 1048576 40% /storage/emulated"),"1.0 GB")
    def test_eta(self):
        self.assertEqual(svc.eta_text(20,100,10),"0:08")
        self.assertEqual(svc.eta_text(20,100,0),"—")
    def test_network_remember_validation(self):
        for endpoint in ("192.168.1.1:5555","[::1]:5555"):
            self.assertTrue(svc.is_network_serial(endpoint))
        for endpoint in ("USB123","bad input:123","host:99999","host:0",""):
            self.assertFalse(svc.is_network_serial(endpoint))
        self.assertLessEqual(svc.reconnect_delay(100),120)
    def test_local_json_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"history.json"
            svc.append_history(path,"File transfer","Dummy","Completed")
            self.assertEqual(svc.read_json(path)["events"][0]["event"],"File transfer")
            self.assertFalse(path.with_name("history.json.tmp").exists())
            path.write_text("broken");self.assertEqual(svc.read_json(path),{})
    def test_queue_snapshot(self):
        src=core.PaneContext("left","local","C:/source",None,"PC")
        dst=core.PaneContext("right","android","/sdcard/Download","A","A")
        job=svc.TransferJob(src,dst,("dummy.txt",),"skip")
        fake=SimpleNamespace(paused=False,_transfer_busy=False,active_job=None,jobs=[job],update_jobs=Mock(),after=Mock(),_delete_busy=False,any_operation=lambda **kw:False)
        with patch.object(core.FileTransferWindow,"_transfer_between_panes",return_value=True) as transfer:
            ui.ModernFileTransfer.run_next(fake)
            self.assertEqual(job.status,"Running")
            self.assertEqual(transfer.call_args.kwargs["destination_context"],dst)
            self.assertEqual(transfer.call_args.kwargs["source_context"],src)
            self.assertEqual(transfer.call_args.kwargs["conflict_policy"],"skip")
    def test_queue_pause(self):
        fake=SimpleNamespace(paused=True,_transfer_busy=False,active_job=None,jobs=[])
        with patch.object(core.FileTransferWindow,"_transfer_between_panes") as transfer:
            ui.ModernFileTransfer.run_next(fake);transfer.assert_not_called()
    def test_cancel_requests_only_active_job(self):
        import threading
        context=core.PaneContext("left","local","C:/dummy",None,"PC")
        job=svc.TransferJob(context,context,("dummy.txt",));job.status="Running"
        cancel=threading.Event()
        fake=SimpleNamespace(job_tree=SimpleNamespace(selection=lambda:[job.id]),jobs=[job], active_job=job,
                             _cancel_transfer=cancel,status_var=Mock(),queue_status=Mock(),queue_window=None,update_jobs=Mock())
        with patch.object(ui.messagebox,"askyesno",return_value=True):ui.ModernFileTransfer.cancel_job(fake)
        self.assertTrue(cancel.is_set())
    def test_flow_wrapping_narrow(self):
        widgets=[Mock() for _ in range(6)]
        for w in widgets: w.winfo_reqwidth.return_value=120
        fake=SimpleNamespace(children_list=widgets,_cols=0,winfo_width=lambda:300,columnconfigure=Mock())
        ui.FlowBar.reflow(fake)
        self.assertEqual(fake._cols,2)
        self.assertEqual(widgets[5].grid_configure.call_args.kwargs["row"],2)
        fake.winfo_width=lambda:900
        ui.FlowBar.reflow(fake);self.assertEqual(fake._cols,6)
    def test_bundled_engine_paths(self):
        fake=SimpleNamespace()
        ui.ModernApp._sync_binary_paths(fake)
        self.assertTrue(fake._adb_path.endswith("bin/adb.exe") or fake._adb_path.endswith("bin\\adb.exe"))
        self.assertTrue(fake._scrcpy_path.endswith("scrcpy.exe"))
    def test_skip_existing_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";dst=Path(tmp)/"dst";src.mkdir();dst.mkdir()
            (src/"old.txt").write_text("new");(src/"new.txt").write_text("fresh");(dst/"old.txt").write_text("original")
            f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
            f._transfer_between_panes("left","right",["old.txt","new.txt"],conflict_policy="skip")
            self.assertEqual((dst/"old.txt").read_text(),"original")
            self.assertEqual((dst/"new.txt").read_text(),"fresh")
            self.assertTrue(f._finish_progress.call_args.args[1])
    def test_rename_conflict_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";dst=Path(tmp)/"dst";src.mkdir();dst.mkdir()
            (src/"dummy.txt").write_text("new");(dst/"dummy.txt").write_text("original")
            f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
            f._transfer_between_panes("left","right",["dummy.txt"],conflict_policy="rename")
            self.assertEqual((dst/"dummy.txt").read_text(),"original")
            copies=list(dst.glob("dummy (copy-*).txt"));self.assertEqual(len(copies),1)
            self.assertEqual(copies[0].read_text(),"new")
    def test_overwrite_regular_file_local(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";dst=Path(tmp)/"dst";src.mkdir();dst.mkdir()
            (src/"dummy.txt").write_text("new");(dst/"dummy.txt").write_text("original")
            f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
            f._transfer_between_panes("left","right",["dummy.txt"],conflict_policy="overwrite")
            self.assertEqual((dst/"dummy.txt").read_text(),"new")
            self.assertEqual((src/"dummy.txt").read_text(),"new")
    def test_overwrite_directory_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";dst=Path(tmp)/"dst";src.mkdir();dst.mkdir()
            (src/"dummy").mkdir();(dst/"dummy").mkdir();(dst/"dummy"/"keep.txt").write_text("safe")
            f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
            f._transfer_between_panes("left","right",["dummy"],conflict_policy="overwrite")
            self.assertFalse(f._finish_progress.call_args.args[1]);self.assertEqual((dst/"dummy"/"keep.txt").read_text(),"safe")
    def test_destination_snapshot_after_navigation(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"src";dst=Path(tmp)/"dst";other=Path(tmp)/"other"
            for d in (src,dst,other):d.mkdir()
            (src/"dummy.txt").write_text("test")
            f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
            dest=f.pane_context("right");f._panes["right"]["path_var"].set(str(other))
            f._transfer_between_panes("left","right",["dummy.txt"],destination_context=dest)
            self.assertTrue((dst/"dummy.txt").exists());self.assertFalse((other/"dummy.txt").exists())
    def test_cancel_subprocess_not_server(self):
        import threading, queue
        fake=SimpleNamespace(app=SimpleNamespace(adb_exe=lambda:"adb",work_dir=lambda:None,ui=Mock()),_cancel_transfer=threading.Event())
        fake._cancel_transfer.set()
        process=Mock();process.poll.return_value=None;process.stdout.read.return_value=""
        with patch.object(m.subprocess,"Popen",return_value=process):
            with self.assertRaises(InterruptedError):m.FileTransferWindow._run_transfer(fake,["-s","A","push","a","/sdcard"],"dummy")
        process.terminate.assert_called_once()

if __name__=="__main__":unittest.main()
