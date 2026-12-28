import unittest
from unittest.mock import Mock
from auto_connect import AutoConnect,connect_fresh,connect_address,unique_services
from wireless_services import parse_devices,parse_mdns

NAME='adb-123-x'
ID=NAME+'._adb-tls-connect._tcp'
OLD='192.168.1.9:38819'
NEW='192.168.1.9:41923'
def ads(addr=OLD):return f'{NAME} _adb-tls-connect._tcp {addr}'
def svc(addr=OLD):return parse_mdns(ads(addr))[0]
def dev(serial=ID,state='device'):return parse_devices(f'{serial} {state} model:Test_Phone')

class AutoTests(unittest.TestCase):
    def test_unknown_never_autoconnected(self):
        a=AutoConnect()
        self.assertIsNone(a.candidate([], [svc()],0))
        a.observe(dev(state='unauthorized'),[svc()])
        self.assertFalse(a.known)
        self.assertIsNone(a.candidate([], [svc()],1))
    def test_observe_verified_and_backoff(self):
        a=AutoConnect()
        a.observe(dev(OLD),[svc()])
        self.assertEqual(a.known,{ID})
        self.assertIsNone(a.candidate(dev(OLD),[svc()],0))
        self.assertEqual(a.candidate([], [svc()],1).address,OLD)
        self.assertIsNone(a.candidate([], [svc()],2))
        self.assertEqual(a.candidate([], [svc()],6).address,OLD)
        self.assertIsNone(a.candidate([], [svc()],7))
        self.assertEqual(a.candidate([], [svc(NEW)],7).address,NEW)
    def test_pause_until_manual_reconnect(self):
        a=AutoConnect([ID]);a.pause(ID)
        self.assertIsNone(a.candidate([], [svc()],0))
        a.observe(dev(),[svc()])
        self.assertIn(ID,a.paused)
        a.remember(ID)
        self.assertEqual(a.candidate([], [svc()],1).serial,ID)
    def test_pairing_port_never_candidate(self):
        a=AutoConnect([ID])
        pair=parse_mdns(f'{NAME} _adb-tls-pairing._tcp {NEW}')
        self.assertIsNone(a.candidate([],pair,0))
    def test_ambiguous_and_missing_not_attempted(self):
        a=AutoConnect([ID]);self.assertIsNone(a.candidate([], [svc(),svc(NEW)],0))
        adb=Mock(return_value=(0,ads()+'\n'+ads(NEW)))
        self.assertFalse(connect_fresh(adb,ID).online)
        self.assertEqual(adb.call_count,1)
    def test_latest_port_used(self):
        adb=Mock(side_effect=[(0,ads(NEW)),(0,''),(0,'connected'),(0,f'{NEW} device')])
        r=connect_fresh(adb,ID)
        self.assertTrue(r.online)
        self.assertEqual(adb.call_args_list[2].args[0],['connect',NEW])
    def test_retry_if_port_changes(self):
        adb=Mock(side_effect=[(0,ads()),(0,''),(0,'actively refused 10061'),(0,''),(0,ads(NEW)),(0,'connected'),(0,f'{ID} device')])
        r=connect_fresh(adb,ID)
        self.assertTrue(r.online);self.assertEqual(r.address,NEW)
        self.assertEqual([c.args[0] for c in adb.call_args_list if c.args[0][0]=='connect'],[['connect',OLD],['connect',NEW]])
    def test_connect_output_not_proof(self):
        adb=Mock(side_effect=[(0,ads()),(0,''),(0,'connected'),(0,f'{OLD} unauthorized'),(0,ads())])
        self.assertFalse(connect_fresh(adb,ID).online)
    def test_already_online_no_connect(self):
        adb=Mock(side_effect=[(0,ads()),(0,f'{ID} device')])
        self.assertTrue(connect_fresh(adb,ID).online)
        self.assertEqual(adb.call_count,2)
    def test_manual_address_can_verify_mdns_serial(self):
        adb=Mock(side_effect=[(0,'connected'),(0,f'{ID} device'),(0,ads())])
        r=connect_address(adb,OLD)
        self.assertTrue(r.online);self.assertEqual(r.service.serial,ID)
    def test_fair_retry_multiple_devices(self):
        second=parse_mdns('adb-456-y _adb-tls-connect._tcp 192.168.1.10:40123')[0]
        a=AutoConnect([ID,second.serial])
        self.assertEqual(a.candidate([], [svc(),second],1).serial,ID)
        self.assertEqual(a.candidate([], [svc(),second],9).serial,second.serial)
