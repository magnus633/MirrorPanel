from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import sys
from runtime_cache import prepare_engine,configure_frozen_runtime

class RuntimeCacheChecks(unittest.TestCase):
    def test_cache_reuse_and_corruption_recovery(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t)
            source=base/'bin';source.mkdir()
            for name in ('adb.exe','scrcpy.exe','scrcpy-server','SDL3.dll'):
                (source/name).write_bytes(name.encode())
            # Include all resource files, not only executables.
            (source/'extra').mkdir()
            (source/'extra'/'logo.png').write_bytes(b'logo')
            root=base/'cache'
            a=prepare_engine(source,root)
            self.assertEqual(prepare_engine(source,root),a)
            self.assertEqual((a/'extra'/'logo.png').read_bytes(),b'logo')
            (a/'SDL3.dll').write_bytes(b'corrupt')
            b=prepare_engine(source,root)
            self.assertNotEqual(a,b)
            self.assertEqual((a/'SDL3.dll').read_bytes(),b'corrupt')
            self.assertEqual((b/'SDL3.dll').read_bytes(),b'SDL3.dll')
            self.assertEqual(prepare_engine(source,root),b)
            (source/'adb.exe').write_bytes(b'new release')
            c=prepare_engine(source,root)
            self.assertNotEqual(c,b)
            self.assertEqual((c/'adb.exe').read_bytes(),b'new release')
            self.assertEqual((b/'adb.exe').read_bytes(),b'adb.exe')
            self.assertEqual(list(root.glob('.stage-*')),[])
    def test_incomplete_source_not_published(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            with self.assertRaises(RuntimeError):
                prepare_engine(root/'missing',root/'cache')

    def test_frozen_settings_and_engine_routing(self):
        with tempfile.TemporaryDirectory() as t:
            base=Path(t);embedded=base/'_MEI';source=embedded/'bin'
            source.mkdir(parents=True)
            for name in ('adb.exe','scrcpy.exe','scrcpy-server'):
                (source/name).write_bytes(name.encode())
            (embedded/'LICENSE_QR_ENCODER.txt').write_bytes(b'license')
            core=SimpleNamespace(resource_path=lambda name:str(embedded/name))
            user=base/'user'
            with patch.dict(sys.modules,{'mirror_core':core}), \
                 patch.object(sys,'frozen',True,create=True), \
                 patch.object(sys,'_MEIPASS',str(embedded),create=True):
                engine=configure_frozen_runtime(user)
                self.assertEqual(Path(core.resource_path('bin')),engine)
                self.assertEqual(Path(core.resource_path(r'bin\adb.exe')),engine/'adb.exe')
                self.assertEqual(core.APP_DIR,str(user/'settings'))
                self.assertEqual(core.SETTINGS_FILE,str(user/'settings'/'mirror_settings.json'))
                self.assertEqual(core.resource_path('LICENSE_QR_ENCODER.txt'),str(embedded/'LICENSE_QR_ENCODER.txt'))
                self.assertEqual((user/'LICENSE_QR_ENCODER.txt').read_bytes(),b'license')
                self.assertTrue((user/'settings').is_dir())

if __name__=='__main__':unittest.main()
