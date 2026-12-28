"""Optional local GUI construction test, no real phone/ADB calls."""
import os,unittest,importlib.util
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'PySide6 not installed')
class QtSmoke(unittest.TestCase):
    def test_window_and_radial_no_adb(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt,QPoint
        from PySide6.QtTest import QTest
        from v3_explorer import Window,FilePane,Radial
        app=QApplication.instance() or QApplication([])
        with patch.object(Window,'refresh_devices'),patch.object(FilePane,'refresh'):
            w=Window();w.timer.stop();w.monitor.stop();w.show();app.processEvents()
            self.assertEqual(w.pages.count(),4)
            self.assertEqual(w.nav.count(),4)
            w.set_page(1);app.processEvents();self.assertFalse(w.right.isVisible())
            w.toggle_dual();app.processEvents();self.assertTrue(w.right.isVisible())
            actions=[]
            r=Radial(w,[(str(i),lambda i=i:actions.append(i)) for i in range(6)])
            r.show_wheel();app.processEvents()
            self.assertFalse(r.isModal())
            QTest.keyClick(r,Qt.Key.Key_2);self.assertEqual(actions,[1]);self.assertFalse(r.isVisible())
            r.show_wheel();QTest.mouseClick(r,Qt.MouseButton.LeftButton,pos=QPoint(165,165));self.assertTrue(r.pinned)
            QTest.keyClick(r,Qt.Key.Key_Up);QTest.keyClick(r,Qt.Key.Key_Return)
            self.assertEqual(actions,[1,0]);self.assertTrue(r.isVisible())
            QTest.keyClick(r,Qt.Key.Key_Escape);self.assertFalse(r.isVisible())
            r.deleteLater();w.closing=True;w.hide();w.deleteLater();app.processEvents()
