import re
import threading
import unittest
from unittest.mock import Mock

from qr_pairing import (Ticket,new_ticket,qr_matrix,pairing_matches,paired_identity,
                        run_qr_pairing,matched_connection)
from wireless_services import parse_mdns

TICKET=Ticket('studio-TestAb1234','AbCdEf987654')
HOST='192.168.1.9'
PAIR=HOST+':41234'
CONNECT=HOST+':38819'
NEW=HOST+':41923'
GUID='adb-117091545E003622-cFNqNP'
IDENTITY=GUID+'._adb-tls-connect._tcp'
PAIR_AD=f'{TICKET.name} _adb-tls-pairing._tcp {PAIR}'
CONNECT_AD=f'{GUID} _adb-tls-connect._tcp {CONNECT}'
NEW_AD=f'{GUID} _adb-tls-connect._tcp {NEW}'

class FakeTime:
    def __init__(self):self.t=0
    def clock(self):return self.t
    def wait(self,s):self.t+=max(s,.01)

class QRPairing(unittest.TestCase):
    def test_ticket_and_matrix(self):
        a=new_ticket();b=new_ticket()
        self.assertNotEqual(a.name,b.name)
        self.assertNotEqual(a.password,b.password)
        self.assertRegex(a.payload(),r'^WIFI:T:ADB;S:studio-[A-Za-z0-9]{10};P:[A-Za-z0-9]{12};;$')
        self.assertNotIn(a.password,repr(a))
        m=qr_matrix(a)
        self.assertEqual(len(m),len(m[0]))
        self.assertTrue(all(not any(row) for row in m[:4]+m[-4:]))
        self.assertTrue(all(not any(row[:4]+row[-4:]) for row in m))
        self.assertTrue(any(any(row) for row in m[4:-4]))
        # Three standard 7x7 finder patterns.
        for y,x in [(4,4),(4,len(m)-11),(len(m)-11,4)]:
            self.assertTrue(all(m[y][x:x+7]))
            self.assertTrue(all(m[i][x] for i in range(y,y+7)))
            self.assertFalse(m[y+1][x+1]);self.assertTrue(m[y+3][x+3])
    def test_match_exact_pairing_name(self):
        services=parse_mdns(PAIR_AD+'\n'+CONNECT_AD+'\n'+'studio-other _adb-tls-pairing._tcp 192.168.1.10:35200')
        self.assertEqual([s.address for s in pairing_matches(services,TICKET)],[PAIR])
        fq=parse_mdns(f'{TICKET.name}._adb-tls-pairing._tcp.local. _adb-tls-pairing._tcp {PAIR}')
        self.assertEqual([s.address for s in pairing_matches(fq,TICKET)],[PAIR])
    def test_match_guid_over_ip(self):
        services=parse_mdns(CONNECT_AD+'\n'+'adb-other _adb-tls-connect._tcp '+HOST+':33333')
        self.assertEqual(matched_connection(services,IDENTITY,HOST).address,CONNECT)
        self.assertIsNone(matched_connection(services,'adb-missing._adb-tls-connect._tcp',HOST))
        self.assertIsNone(matched_connection(services,'',HOST))
    def test_pair_success_parser(self):
        self.assertEqual(paired_identity(0,f'Enter pairing code: Successfully paired to {PAIR} [guid={GUID}]'),(True,IDENTITY))
        self.assertEqual(paired_identity(1,'Successfully paired to x'),(False,''))
        self.assertEqual(paired_identity(0,'Failed: Successfully paired but server returned unknown response='),(False,''))
    def run_fake(self,adb,pair,cancel=None):
        t=FakeTime()
        return run_qr_pairing(TICKET,adb,pair,cancel or threading.Event(),scan_timeout=2,connect_timeout=2,clock=t.clock,wait=t.wait)
    def test_scanned_and_auto_online(self):
        adb=Mock(side_effect=[(0,PAIR_AD),(0,f'{IDENTITY} device model:RS4')])
        pair=Mock(return_value=(0,f'Successfully paired to {PAIR} [guid={GUID}]'))
        res=self.run_fake(adb,pair)
        pair.assert_called_once_with(PAIR,TICKET.password)
        self.assertEqual(res.state,'online');self.assertEqual(res.serial,IDENTITY)
        self.assertEqual(adb.call_count,2)
    def test_pair_port_never_used_as_connect_port(self):
        adb=Mock(side_effect=[(0,PAIR_AD),(0,''),(0,CONNECT_AD),(0,'connected'),(0,f'{CONNECT} device')])
        pair=Mock(return_value=(0,f'Successfully paired to {PAIR} [guid={GUID}]'))
        res=self.run_fake(adb,pair)
        self.assertEqual(res.state,'online')
        self.assertEqual(res.serial,CONNECT)
        self.assertEqual([c.args[0] for c in adb.call_args_list if c.args[0][0]=='connect'],[['connect',CONNECT]])
    def test_refused_then_fresh_ad(self):
        adb=Mock(side_effect=[(0,PAIR_AD),(0,''),(0,CONNECT_AD),(0,'actively refused'),(0,''),
                              (0,''),(0,NEW_AD),(0,'connected'),(0,f'{IDENTITY} device')])
        pair=Mock(return_value=(0,f'Successfully paired to {PAIR} [guid={GUID}]'))
        res=self.run_fake(adb,pair)
        self.assertEqual(res.state,'online')
        self.assertEqual([c.args[0] for c in adb.call_args_list if c.args[0][0]=='connect'],[['connect',CONNECT],['connect',NEW]])
    def test_no_advertisement_no_pair(self):
        pair=Mock()
        res=self.run_fake(Mock(return_value=(0,CONNECT_AD)),pair)
        self.assertEqual(res.state,'timeout');pair.assert_not_called()
    def test_ambiguous_scan_refused(self):
        pair=Mock()
        res=self.run_fake(Mock(return_value=(0,PAIR_AD+'\n'+f'{TICKET.name} _adb-tls-pairing._tcp 192.168.1.10:41234')),pair)
        self.assertEqual(res.state,'timeout');pair.assert_not_called()
    def test_cancel_before_scan(self):
        ev=threading.Event();ev.set();pair=Mock();adb=Mock()
        res=self.run_fake(adb,pair,ev)
        self.assertEqual(res.state,'cancelled');pair.assert_not_called();adb.assert_not_called()
    def test_pair_failure_does_not_leak_password(self):
        pair=Mock(return_value=(1,'Failed '+TICKET.password))
        res=self.run_fake(Mock(return_value=(0,PAIR_AD)),pair)
        self.assertEqual(res.state,'failed');self.assertNotIn(TICKET.password,res.message)
    def test_paired_offline_is_not_pair_failure(self):
        def adb(args,timeout=0):
            return (0,PAIR_AD) if args==['mdns','services'] else (0,'')
        res=self.run_fake(adb,Mock(return_value=(0,f'Successfully paired to {PAIR} [guid={GUID}]')))
        self.assertEqual(res.state,'paired_offline');self.assertEqual(res.identity,IDENTITY)
    def test_mdns_error_diagnostic(self):
        pair=Mock()
        res=self.run_fake(Mock(return_value=(1,'error')),pair)
        self.assertEqual(res.state,'timeout');self.assertIn('mDNS',res.message);pair.assert_not_called()

if __name__=='__main__':unittest.main()
