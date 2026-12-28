from pathlib import Path,PureWindowsPath
import tempfile
import unittest
from build_windows import APP,ROOT,REQUIRED,windows_pe_machine,is_windows_x64_exe,pyinstaller_command,verify_source_engine,verify_exe

class BuilderChecks(unittest.TestCase):
    def test_windows_pe_inputs(self):
        self.assertIn(windows_pe_machine(ROOT/'bin/adb.exe'),(0x14c,0x8664))
        self.assertTrue(is_windows_x64_exe(ROOT/'bin/scrcpy.exe'))
        self.assertFalse(is_windows_x64_exe(ROOT/'README.md'))
    def test_pyinstaller_uses_onefile_and_bundle(self):
        cmd=pyinstaller_command('python.exe','dist','work','spec')
        for item in ('--onefile','--windowed','--noupx',f"{ROOT/'bin'}:bin",str(ROOT/'MirrorPanel.ico'),str(ROOT/'version_info.txt'),str(ROOT/'mirrorpanel_entry.py')):
            self.assertIn(item,cmd)
        self.assertNotIn('--onedir',cmd)
        for i,arg in enumerate(cmd):
            if arg=='--add-data':
                source,dest=cmd[i+1].rsplit(':',1)
                self.assertTrue(Path(source).is_absolute())
                self.assertTrue(Path(source).exists())
                self.assertIn(dest,('bin','.'))
    def test_windows_drive_and_spaces_in_source_paths(self):
        root=PureWindowsPath(r'C:\Users\USER\Downloads\new mirror panel 2\MirrorPanel_V3.2_EXE_Builder')
        spec=PureWindowsPath(r'C:\TEMP\MP32\spec')
        cmd=pyinstaller_command('python.exe','dist','work',spec,source_root=root)
        self.assertIn(str(root/'bin')+':bin',cmd)
        self.assertIn(str(root/'LICENSE_QR_ENCODER.txt')+':.',cmd)
        self.assertIn(str(root/'MirrorPanel.ico'),cmd)
        self.assertIn(str(root/'version_info.txt'),cmd)
        self.assertEqual(cmd[-1],str(root/'mirrorpanel_entry.py'))
        data=[cmd[i+1].rsplit(':',1) for i,v in enumerate(cmd) if v=='--add-data']
        self.assertTrue(all(PureWindowsPath(src).is_absolute() for src,dest in data))
        self.assertTrue(all('new mirror panel 2' in src for src,dest in data))
        self.assertTrue(all(str(spec) not in src for src,dest in data))
    def test_verify_onefile(self):
        import shutil
        verify_source_engine(ROOT/'bin')
        with tempfile.TemporaryDirectory() as t:
            exe=Path(t)/(APP+'.exe')
            with self.assertRaises(RuntimeError):verify_exe(exe)
            # Existing x64 PE used only as a fixture.
            shutil.copyfile(ROOT/'bin/scrcpy.exe',exe)
            self.assertEqual(verify_exe(exe),exe)
            self.assertEqual(list(Path(t).iterdir()),[exe])
            with self.assertRaises(RuntimeError):verify_source_engine(Path(t))

if __name__=='__main__':unittest.main()
