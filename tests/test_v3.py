import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
import v3_services as v3
import v2_ui as ui
from test_regression import manager, pane, m

class V3Tests(unittest.TestCase):
    def set_up_move(self, tmp):
        src=Path(tmp)/"src";dst=Path(tmp)/"dst";src.mkdir();dst.mkdir()
        f=manager(pane("local",str(src)),pane("local",str(dst)));f._start_progress=Mock()
        return src,dst,f
    def test_verified_move_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,f=self.set_up_move(tmp);(src/"a.txt").write_text("hello")
            f._transfer_between_panes("left","right",["a.txt"],move=True)
            self.assertFalse((src/"a.txt").exists());self.assertEqual((dst/"a.txt").read_text(),"hello")
            self.assertTrue(f._finish_progress.call_args.args[1])
    def test_verified_move_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,f=self.set_up_move(tmp);(src/"folder"/"empty").mkdir(parents=True);(src/"folder"/"a.txt").write_text("hello")
            f._transfer_between_panes("left","right",["folder"],move=True)
            self.assertFalse((src/"folder").exists());self.assertEqual((dst/"folder"/"a.txt").read_text(),"hello")
            self.assertTrue((dst/"folder"/"empty").is_dir())
    def test_move_conflict_never_skips_or_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,f=self.set_up_move(tmp);(src/"a.txt").write_text("new");(dst/"a.txt").write_text("old")
            f._transfer_between_panes("left","right",["a.txt"],move=True,conflict_policy="overwrite")
            self.assertTrue((src/"a.txt").exists());self.assertEqual((dst/"a.txt").read_text(),"old")
            self.assertFalse(f._finish_progress.call_args.args[1])
    def test_move_corrupt_destination_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,f=self.set_up_move(tmp);(src/"a.txt").write_text("hello")
            original=m.shutil.copy2
            def corrupt(a,b):
                original(a,b);Path(b).write_text("bad")
            with patch.object(m.shutil,"copy2",side_effect=corrupt):f._transfer_between_panes("left","right",["a.txt"],move=True)
            self.assertEqual((src/"a.txt").read_text(),"hello");self.assertFalse(f._finish_progress.call_args.args[1])
    def test_move_source_changed_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            src,dst,f=self.set_up_move(tmp);(src/"a.txt").write_text("hello")
            original=m.shutil.copy2
            def mutate(a,b):
                original(a,b);Path(a).write_text("changed")
            with patch.object(m.shutil,"copy2",side_effect=mutate):f._transfer_between_panes("left","right",["a.txt"],move=True)
            self.assertEqual((src/"a.txt").read_text(),"changed");self.assertFalse(f._finish_progress.call_args.args[1])
    def test_manifest_symlink_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);(base/"file").write_text("data")
            try:(base/"link").symlink_to(base/"file")
            except OSError:self.skipTest("symlink unavailable")
            with self.assertRaises(ValueError):v3.local_manifest(base)
    def test_manifest_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            event=threading.Event();event.set()
            with self.assertRaises(InterruptedError):v3.local_manifest(tmp,event)
    @unittest.skipIf(os.name=="nt","POSIX shell test")
    def test_remote_manifest_script_real_shell_dummy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"folder with space";root.mkdir();(root/"empty").mkdir();(root/"a'file.txt").write_bytes(b"abc")
            r=subprocess.run(["sh","-c",v3.remote_manifest_command(str(root))],capture_output=True,text=True)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertEqual(v3.parse_remote_manifest(r.stdout),v3.local_manifest(root))
    def test_remote_manifest_reject_partial(self):
        for out in ("", "F\0.\0bad\0END\0","D\0.\0\0ERROR\0END\0","D\0.\0\0"):
            with self.assertRaises(ValueError):v3.parse_remote_manifest(out)
    def test_remote_delete_parent_protection(self):
        shell=Mock(return_value=(0,"/storage/emulated/0/Download"))
        self.assertEqual(v3.safe_remote_parent(shell,"SERIAL","/sdcard/Download/a"),"/storage/emulated/0/Download")
        shell.return_value=(0,"/data/system")
        with self.assertRaises(ValueError):v3.safe_remote_parent(shell,"SERIAL","/sdcard/alias/a")
    def test_apk_result(self):
        self.assertEqual(v3.apk_result(0,"Performing Streamed Install\nSuccess")[0],"Berhasil")
        self.assertEqual(v3.apk_result(1,"Failure [INSTALL_FAILED_OLDER_SDK]")[0],"Gagal")
        self.assertEqual(v3.apk_result(124,"adb timeout")[0],"Timeout")
        self.assertEqual(v3.apk_result(0,"Not Success")[0],"Gagal")
    def test_endpoints(self):
        self.assertEqual(v3.endpoint("192.168.1.5:37123"),"192.168.1.5:37123")
        self.assertEqual(v3.endpoint("10.0.0.2",5555),"10.0.0.2:5555")
        self.assertEqual(v3.endpoint("[::1]:4321"),"[::1]:4321")
        for address in ("192.168.1.2","bad;cmd:123","10.0.0.2:0","10.0.0.2:65536","1.1.1.1:bad"):
            with self.assertRaises(ValueError):v3.endpoint(address)
    def test_cut_snapshot(self):
        c=m.PaneContext("left","local","C:/dummy",None,"PC")
        fake=SimpleNamespace(active_side="left",_selected_entries=lambda side:[("item.txt",{})],
            pane_context=lambda side:c,clipboard_label=Mock(),status_var=Mock())
        ui.ModernFileTransfer.remember_selection(fake,True)
        self.assertEqual(fake.clipboard_context,c);self.assertTrue(fake.clipboard_move)
        self.assertEqual(fake.clipboard_items,["item.txt"])
    def test_paste_through_active_target(self):
        c=m.PaneContext("left","android","/sdcard/Download","A","HP")
        d=m.PaneContext("left","android","/sdcard/Documents","A","HP")
        fake=SimpleNamespace(active_side="left",clipboard_context=c,clipboard_items=["a"],clipboard_move=True,
            pane_context=lambda side:d,_transfer_between_panes=Mock())
        ui.ModernFileTransfer.paste(fake)
        fake._transfer_between_panes.assert_called_once_with("left","left",["a"],source_context=c,move=True)
    def test_same_source_paste_uses_other_pane(self):
        c=m.PaneContext("left","local","C:/source",None,"PC")
        fake=SimpleNamespace(active_side="left",clipboard_context=c,clipboard_items=["a"],clipboard_move=False,
            pane_context=lambda side:c,_transfer_between_panes=Mock())
        ui.ModernFileTransfer.paste(fake)
        fake._transfer_between_panes.assert_called_once_with("left","right",["a"],source_context=c,move=False)
    def test_remote_move_hash_failure_cannot_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)
            f=manager(pane("android","/sdcard/Download","A"),pane("local",tmp))
            f._start_progress=Mock();f._update_progress=Mock();f._remote_size=Mock(return_value=4)
            def pull(args,label,report_progress=True):
                (Path(args[-1])/"a.txt").write_text("wrong")
                return ""
            f._run_transfer=pull;f._adb_shell_rc=Mock(return_value=(0,""))
            expected={".":("F","0"*64)}
            def manifest(context,path,shell,cancel):
                return expected if context.kind=="android" else v3.local_manifest(path)
            with patch.object(m,"make_manifest",side_effect=manifest):
                f._transfer_between_panes("left","right",["a.txt"],move=True)
            self.assertFalse(f._finish_progress.call_args.args[1]);f._adb_shell_rc.assert_not_called()
    def test_remote_move_verified_exact_serial(self):
        with tempfile.TemporaryDirectory() as tmp:
            f=manager(pane("android","/sdcard/Download","A"),pane("local",tmp))
            f._start_progress=Mock();f._update_progress=Mock();f._remote_size=Mock(return_value=5)
            import hashlib
            expected={".":("F",hashlib.sha256(b"hello").hexdigest())}
            def pull(args,label,report_progress=True):
                (Path(args[-1])/"a.txt").write_text("hello")
                return ""
            f._run_transfer=pull;f._adb_shell_rc=Mock(return_value=(0,""))
            def manifest(context,path,shell,cancel):
                return expected if context.kind=="android" else v3.local_manifest(path)
            with patch.object(m,"make_manifest",side_effect=manifest),patch.object(m,"safe_remote_parent",return_value="/storage/emulated/0/Download"):
                f._transfer_between_panes("left","right",["a.txt"],move=True)
            self.assertTrue(f._finish_progress.call_args.args[1])
            f._adb_shell_rc.assert_called_once_with(["rm","-rf","/sdcard/Download/a.txt"],timeout=180,serial="A")
    def test_narrow_panes_reflow(self):
        host=Mock();host.winfo_width.return_value=650
        a=Mock();b=Mock()
        fake=SimpleNamespace(_stacked=None,pane_host=host,_panes={"left":{"frame":a},"right":{"frame":b}},left_list=Mock(),right_list=Mock())
        ui.ModernFileTransfer.reflow_panes(fake)
        self.assertTrue(fake._stacked);self.assertEqual(b.grid_configure.call_args.kwargs["row"],1)
        host.winfo_width.return_value=1000
        ui.ModernFileTransfer.reflow_panes(fake)
        self.assertFalse(fake._stacked);self.assertEqual(b.grid_configure.call_args.kwargs["column"],1)
    def test_delete_decline_no_operation(self):
        ctx=m.PaneContext("right","android","/sdcard/Download","A","HP")
        fake=SimpleNamespace(any_operation=lambda **kw:False,pane_context=lambda side:ctx,active_side="right",
            _selected_entries=lambda pos:[("a.txt",{})],app=Mock(),status_var=Mock())
        with patch.object(ui.messagebox,"askyesno",return_value=False):ui.ModernFileTransfer._ctx_delete(fake)
        fake.app.bg.assert_not_called()
if __name__=="__main__":unittest.main()
