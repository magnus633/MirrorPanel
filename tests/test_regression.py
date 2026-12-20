"""No real ADB calls: file operations are mocked or use temporary dummy data."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

path = Path(__file__).resolve().parents[1] / "mirror_core.py"
spec = importlib.util.spec_from_file_location("mirrorpanel_rc1", path)
m = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = m
spec.loader.exec_module(m)

class Var:
    def __init__(self, value=""): self.value = value
    def get(self): return self.value
    def set(self, value): self.value = value

class Worker:
    def __init__(self):
        self.calls = []
        self.log = Mock()
        self.result = (0, "Success")
    def bg(self, fn): fn()
    def ui(self, fn): fn()
    def adb_result(self, args, timeout=25):
        self.calls.append((args, timeout))
        return self.result

def bind(obj, cls, names):
    for name in names:
        setattr(obj, name, types.MethodType(getattr(cls, name), obj))
    return obj

def pane(kind, path, serial=None, title="test"):
    return {"side_type": kind, "serial": serial, "path_var": Var(path),
            "title": title, "items": []}

def manager(left, right):
    f = types.SimpleNamespace(_panes={"left": left, "right": right}, active_side="left",
                              app=Worker(), status_var=Var(), winfo_exists=lambda: True,
                              _transfer_busy=False, clipboard_context=None, clipboard_items=[],
                              _selected_entries=lambda side: [("dummy.txt", {})],
                              _finish_progress=Mock(), refresh_pane=Mock())
    return bind(f, m.FileTransferWindow, ["pane_context", "context_is_current", "refresh_context",
        "report_file_operation", "_adb_shell_command", "_adb_shell_rc", "_ctx_new_folder", "mkdir_pane",
        "_ctx_rename", "_ctx_delete", "copy_selected", "paste", "_transfer_between_panes", "_transfer_finished",
        "_remote_size", "_remote_size_du", "_remote_size_ls", "_local_size"])

class Tests(unittest.TestCase):
    def test_invalid_child_names(self):
        for name in ("../x", "..", "/", "a\\b", "", "bad\x00"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.validate_child_name(name)
        for name in ("CON", "nul.txt", "x:y", "name."):
            with self.subTest(name=name), self.assertRaises(ValueError):
                m.validate_child_name(name, windows=True)

    def test_remote_child_target(self):
        c = m.PaneContext("left", "android", "/sdcard/Download/", "A", "A")
        self.assertEqual(m.child_path(c, "file.txt", True), "/sdcard/Download/file.txt")

    def test_remote_requires_serial_and_safe_root(self):
        for serial, directory in [(None, "/sdcard"), ("A", "/system"), ("A", "/sdcard/../system")]:
            with self.assertRaises(ValueError):
                m.child_path(m.PaneContext("left", "android", directory, serial, "A"), "x", True)

    def test_device_label_and_offline(self):
        a = types.SimpleNamespace(dev_var=Var("A [MIRRORING]"), device_labels={"A [MIRRORING]": "A"},
            devices={"A": "A"}, device_states={"A": "device"})
        self.assertEqual(m.App.current_serial(a), "A")
        a.device_states["A"] = "offline"
        self.assertIsNone(m.App.current_serial(a))

    def test_mirroring_label_keeps_selection(self):
        p = Mock(); p.poll.return_value = None
        a = types.SimpleNamespace(devices={"A": "A", "B": "B"}, device_labels={"A": "A", "B": "B"},
            dev_var=Var("B"), procs={"B": p}, dev_combo={}, dev_status_var=Var())
        m.App._refresh_device_labels(a)
        self.assertEqual(a.dev_var.get(), "B  [MIRRORING]")
        self.assertEqual(a.device_labels[a.dev_var.get()], "B")

    def test_app_force_stop_uses_list(self):
        app = Worker()
        obj = types.SimpleNamespace(app=app, serial="B", status_var=Var(), _selected_packages=lambda:["com.example.dummy"])
        bind(obj, m.AppManagerWindow, ["_run_shell", "force_stop_selected"])
        obj.force_stop_selected()
        self.assertEqual(app.calls[0][0], ["-s", "B", "shell", "am", "force-stop", "com.example.dummy"])

    def test_clear_data_cancel_and_confirm(self):
        app = Worker()
        obj = types.SimpleNamespace(app=app, serial="B", status_var=Var(), _selected_packages=lambda:["com.example.dummy"])
        bind(obj, m.AppManagerWindow, ["_run_shell", "clear_data_selected"])
        with patch.object(m.messagebox, "askyesno", return_value=False):
            obj.clear_data_selected()
        self.assertEqual(app.calls, [])
        with patch.object(m.messagebox, "askyesno", return_value=True):
            obj.clear_data_selected()
        self.assertEqual(app.calls[0][0], ["-s", "B", "shell", "pm", "clear", "com.example.dummy"])

    def test_force_stop_adb_failure_not_success(self):
        app = Worker(); app.result = (1, "device offline")
        obj = types.SimpleNamespace(app=app, serial="B", status_var=Var(), _selected_packages=lambda:["com.example.dummy"])
        bind(obj, m.AppManagerWindow, ["_run_shell", "force_stop_selected"])
        with patch.object(m.messagebox, "showerror") as error:
            obj.force_stop_selected()
        error.assert_called_once()
        self.assertFalse(obj.status_var.get().startswith("Berhenti"))

    def test_new_folder_on_left(self):
        f = manager(pane("android","/sdcard/Download","A"), pane("android","/sdcard/Documents","B"))
        with patch.object(m.simpledialog, "askstring", return_value="new folder"):
            f._ctx_new_folder()
        self.assertEqual(f.app.calls[0][0][:3], ["-s", "A", "shell"])
        self.assertIn("/sdcard/Download/new folder", f.app.calls[0][0][3])

    def test_remote_rename_uses_exact_context(self):
        f = manager(pane("android","/sdcard/Download","A"), pane("android","/sdcard/Documents","B"))
        f._adb_shell_command = Mock(return_value=(0, "FREE"))
        f._adb_shell_rc = Mock(return_value=(0, ""))
        with patch.object(m.simpledialog, "askstring", return_value="renamed.txt"):
            f._ctx_rename()
        f._adb_shell_rc.assert_called_once_with(["mv", "/sdcard/Download/dummy.txt",
            "/sdcard/Download/renamed.txt"], timeout=30, serial="A")

    def test_local_rename_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            f = manager(pane("local",folder), pane("android","/sdcard/Documents","B"))
            (Path(folder)/"dummy.txt").write_text("dummy")
            with patch.object(m.simpledialog, "askstring", return_value="renamed.txt"):
                f._ctx_rename()
            self.assertTrue((Path(folder)/"renamed.txt").exists())
            f._selected_entries = lambda side: [("renamed.txt", {})]
            with patch.object(m.messagebox, "askyesno", return_value=True):
                f._ctx_delete()
            self.assertFalse((Path(folder)/"renamed.txt").exists())
            self.assertEqual(f.app.calls, [])

    def test_remote_delete_cancel_and_correct_serial(self):
        f = manager(pane("android","/sdcard/Download","A"), pane("android","/sdcard/Documents","B"))
        f.active_side = "right"
        with patch.object(m.messagebox, "askyesno", return_value=False):
            f._ctx_delete()
        self.assertEqual(f.app.calls, [])
        with patch.object(m.messagebox, "askyesno", return_value=True):
            f._ctx_delete()
        self.assertEqual(f.app.calls[0][0], ["-s", "B", "shell", "rm -rf /sdcard/Documents/dummy.txt"])

    def test_copy_snapshot_kept(self):
        f = manager(pane("android","/sdcard/Download","A"), pane("android","/sdcard/Documents","B"))
        f.copy_selected()
        f._panes["left"]["path_var"].set("/sdcard/Other")
        f._panes["left"]["serial"] = "C"
        f._transfer_between_panes = Mock()
        f.paste()
        snapshot = f._transfer_between_panes.call_args.kwargs["source_context"]
        self.assertEqual((snapshot.serial,snapshot.directory),("A","/sdcard/Download"))

    def test_remote_size_uses_serial(self):
        f = manager(pane("android","/sdcard/Download","A"), pane("android","/sdcard/Documents","B"))
        f._adb_shell_command = Mock(return_value=(0, "2 /sdcard/Documents/dummy.txt"))
        self.assertEqual(f._remote_size(["/sdcard/Documents/dummy.txt"], "B"), 2048)
        self.assertEqual(f._adb_shell_command.call_args.kwargs["serial"], "B")

    def test_local_copy_and_existing_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/"src"; dst = Path(folder)/"dst"
            src.mkdir(); dst.mkdir()
            (src/"dummy.txt").write_text("original")
            f = manager(pane("local",str(src)),pane("local",str(dst)))
            f._start_progress = Mock(); f._update_progress = Mock()
            f._transfer_between_panes("left","right",["dummy.txt"])
            self.assertEqual((dst/"dummy.txt").read_text(),"original")
            self.assertTrue(f._finish_progress.call_args.args[1])
            (src/"dummy.txt").write_text("changed")
            f._transfer_between_panes("left","right",["dummy.txt"])
            self.assertEqual((dst/"dummy.txt").read_text(),"original")
            self.assertFalse(f._finish_progress.call_args.args[1])
            self.assertFalse(f._transfer_busy)

    def test_mock_phone_to_phone_correct_serials(self):
        f = manager(pane("android","/sdcard/Download","A"),pane("android","/sdcard/Documents","B"))
        f._start_progress = Mock(); f._update_progress = Mock()
        f._remote_size = Mock(return_value=6)
        f._adb_shell_command = Mock(side_effect=lambda command, **kw: (0,"READY" if "echo READY" in command else ""))
        transfers = []
        def fake_run(args,label,report_progress=True):
            transfers.append(args)
            if args[2]=="pull":
                (Path(args[-1])/"dummy.txt").write_text("dummy!")
            return ""
        f._run_transfer = fake_run
        f._transfer_between_panes("left","right",["dummy.txt"])
        self.assertEqual([x[:3] for x in transfers],[["-s","A","pull"],["-s","B","push"]])
        self.assertTrue(f._finish_progress.call_args.args[1])
        self.assertTrue(all(call.kwargs["serial"]=="B" for call in f._adb_shell_command.call_args_list))

    def test_mock_remote_to_local(self):
        with tempfile.TemporaryDirectory() as folder:
            f = manager(pane("android","/sdcard/Download","A"),pane("local",folder))
            f._start_progress = Mock(); f._update_progress = Mock()
            f._remote_size = Mock(return_value=6)
            def fake_run(args,label,report_progress=True):
                self.assertEqual(args[:3],["-s","A","pull"])
                (Path(args[-1])/"dummy.txt").write_text("dummy!")
                return ""
            f._run_transfer = fake_run
            f._transfer_between_panes("left","right",["dummy.txt"])
            self.assertEqual((Path(folder)/"dummy.txt").read_text(),"dummy!")
            self.assertEqual(list(Path(folder).iterdir()),[Path(folder)/"dummy.txt"])

    def test_mock_pc_to_android(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/"dummy.txt").write_text("dummy!")
            f = manager(pane("local",folder),pane("android","/sdcard/Documents","B"))
            f._start_progress = Mock(); f._update_progress = Mock()
            f._adb_shell_command = Mock(side_effect=lambda command, **kw: (0,"READY" if "echo READY" in command else ""))
            f._run_transfer = Mock(return_value="")
            f._transfer_between_panes("left","right",["dummy.txt"])
            self.assertEqual(f._run_transfer.call_args.args[0][:3],["-s","B","push"])
            self.assertTrue(f._finish_progress.call_args.args[1])

    def test_callback_pump_continues(self):
        import queue
        obj = types.SimpleNamespace(q=queue.Queue(), root=types.SimpleNamespace(after=Mock()), log=Mock())
        def broken(): raise RuntimeError("dummy")
        after=Mock()
        obj.q.put(broken); obj.q.put(after)
        obj.pump=lambda:None
        m.App.pump(obj)
        after.assert_called_once()
        obj.root.after.assert_called_once()

    def test_unique_output_name(self):
        a = m.unique_output_name("screenshot","192.168.1.10:5555","png")
        b = m.unique_output_name("screenshot","192.168.1.10:5555","png")
        self.assertNotEqual(a,b)
        self.assertNotIn(":",a)

if __name__ == "__main__":
    unittest.main()
