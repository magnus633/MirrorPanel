import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace
from wireless_services import parse_devices,parse_mdns,network_serial,attached_service,pairing_choices
from qt_engine import Engine,TransferAdapter
from mirror_core import PaneContext

class WirelessTest(unittest.TestCase):
    def test_device_type(self):
        items=parse_devices('List of devices attached\nUSB123 device product:p model:My_Phone\nadb-X-a._adb-tls-connect._tcp device model:Pixel_8\n192.168.1.20:5555 offline\n')
        self.assertEqual([d.connection for d in items],['USB','WiFi','WiFi'])
        self.assertEqual(items[1].model,'Pixel 8');self.assertEqual(items[2].state,'offline')
        self.assertFalse(network_serial('USB123'))
    def test_mdns(self):
        items=parse_mdns('List of discovered mdns services\nadb-X-a _adb-tls-connect._tcp 192.168.1.8:38133\nadb-X-b _adb-tls-pairing._tcp 192.168.1.8:39001\nadb-X-c _adb-tls-connect._tcp 8.8.8.8:111\nbad _http._tcp 192.168.1.8:80\nadb-bad _adb-tls-connect._tcp 192.168.1.8:99999\n')
        self.assertEqual(len(items),2);self.assertEqual(items[0].serial,'adb-X-a._adb-tls-connect._tcp')
        self.assertEqual(pairing_choices(items,items[0])[0].address,'192.168.1.8:39001')
        self.assertTrue(attached_service(items[0],parse_devices('adb-X-a._adb-tls-connect._tcp device')))
        self.assertFalse(attached_service(items[1],parse_devices('adb-X-a._adb-tls-connect._tcp device')))
    def test_new_port(self):
        a=parse_mdns('adb-X-a _adb-tls-connect._tcp 192.168.1.8:38133')[0]
        b=parse_mdns('adb-X-a _adb-tls-connect._tcp 192.168.1.8:38134')[0]
        self.assertEqual(a.serial,b.serial);self.assertNotEqual(a.address,b.address)

class AdapterTest(unittest.TestCase):
    def adapter(self):
        app=SimpleNamespace(ui=lambda fn:fn(),bg=lambda fn:fn(),log=Mock(),adb_result=Mock())
        result=Mock()
        return TransferAdapter(app,Mock(),Mock(),result), result
    def test_copy_move_and_conflict(self):
        with tempfile.TemporaryDirectory() as t:
            src=Path(t)/'src';dst=Path(t)/'dst';src.mkdir();dst.mkdir()
            a,b=PaneContext('left','local',str(src),None,'PC'),PaneContext('right','local',str(dst),None,'PC')
            (src/'data.txt').write_text('mirror-data')
            adapter,done=self.adapter()
            self.assertTrue(adapter.start(a,b,['data.txt']))
            self.assertEqual((dst/'data.txt').read_text(),'mirror-data');self.assertTrue((src/'data.txt').exists());self.assertTrue(done.call_args.args[1])
            self.assertTrue(adapter.start(a,b,['data.txt'],True))
            self.assertTrue((src/'data.txt').exists());self.assertFalse(done.call_args.args[1])
            (dst/'data.txt').unlink()
            self.assertTrue(adapter.start(a,b,['data.txt'],True))
            self.assertTrue(done.call_args.args[1]);self.assertFalse((src/'data.txt').exists());self.assertEqual((dst/'data.txt').read_text(),'mirror-data')
    def test_wifi_push_targets_exact_serial(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'file.txt';p.write_text('x')
            serial='adb-X-a._adb-tls-connect._tcp'
            a,b=PaneContext('left','local',t,None,'PC'),PaneContext('right','android','/sdcard/Download',serial,'WiFi')
            engine,result=self.adapter()
            engine._adb_shell_command=Mock(side_effect=lambda cmd, **kw: (0,'READY') if 'echo READY' in cmd else (0,''))
            engine._run_transfer=Mock(return_value='')
            self.assertTrue(engine.start(a,b,['file.txt']))
            self.assertTrue(result.call_args.args[1])
            self.assertEqual(engine._run_transfer.call_args.args[0],['-s',serial,'push',str(p),'/sdcard/Download'])
    def test_wifi_pull_staged_to_pc(self):
        with tempfile.TemporaryDirectory() as t:
            serial='adb-X-a._adb-tls-connect._tcp'
            a,b=PaneContext('left','android','/sdcard/Download',serial,'WiFi'),PaneContext('right','local',t,None,'PC')
            adapter,done=self.adapter();adapter._remote_size=Mock(return_value=3)
            def pull(args,label,report_progress=True):
                self.assertEqual(args[:3],['-s',serial,'pull'])
                (Path(args[-1])/'x.txt').write_bytes(b'abc')
                return ''
            adapter._run_transfer=Mock(side_effect=pull)
            self.assertTrue(adapter.start(a,b,['x.txt']))
            self.assertTrue(done.call_args.args[1])
            self.assertEqual((Path(t)/'x.txt').read_bytes(),b'abc')
    def test_device_identifier_mirror_cmd(self):
        e=Engine();serial='adb-X-a._adb-tls-connect._tcp'
        self.assertEqual(e.build_cmd(serial)[1:3],['-s',serial])

if __name__=='__main__':unittest.main()
