"""Android Wireless Debugging QR enrollment with a short-lived, one-session secret.

Only explicitly scanned QR tickets are honored. ADB performs authentication;
this module does not probe addresses, bypass device consent, or save secrets.
"""
from dataclasses import dataclass
import ipaddress
import re
import secrets
import string
import time

from auto_connect import TLS, online_device, unique_services
from wireless_services import parse_devices, parse_mdns
from vendor_qrencoder import QRCode, QRErrorCorrectLevel

PAIRING = '_adb-tls-pairing._tcp'
SUFFIX = '.' + TLS
SCAN_SECONDS = 120

@dataclass(frozen=True, repr=False)
class Ticket:
    name: str
    password: str
    def payload(self):
        # Both values are generated from QR-safe ASCII only.
        return f'WIFI:T:ADB;S:{self.name};P:{self.password};;'

def new_ticket():
    alphabet = string.ascii_letters + string.digits
    rand = lambda count: ''.join(secrets.choice(alphabet) for _ in range(count))
    return Ticket('studio-' + rand(10), rand(12))

def qr_matrix(ticket):
    qr = QRCode(None, QRErrorCorrectLevel.M)
    qr.addData(ticket.payload())
    qr.make()
    # A four-module white quiet zone, including when rendered in Dark mode.
    width = qr.moduleCount + 8
    return ([[False] * width for _ in range(4)] +
            [[False] * 4 + [bool(v) for v in row] + [False] * 4 for row in qr.modules] +
            [[False] * width for _ in range(4)])

def pairing_matches(services, ticket):
    valid_names = {ticket.name, ticket.name + '.' + PAIRING,
                   ticket.name + '.' + PAIRING + '.local'}
    unique = {s.address: s for s in services
              if s.kind == PAIRING and s.name.rstrip('.') in valid_names}
    return list(unique.values())

def paired_identity(rc, output):
    if rc or not re.search(r'\bSuccessfully paired to\b', output, re.I):
        return False, ''
    match = re.search(r'\[guid=([A-Za-z0-9_.-]{1,120})\]', output)
    if not match:
        return True, ''
    name = match.group(1)
    if not name.startswith('adb-'):
        return True, ''
    return True, name if name.endswith(SUFFIX) else name + SUFFIX

def host_key(host):
    try:
        return ipaddress.ip_address(host.strip('[]'))
    except ValueError:
        return host

def matched_connection(services, identity, host):
    candidates = unique_services(services)
    if identity:
        # The GUID came from the authenticated pairing exchange.
        return candidates.get(identity)
    matches = [s for s in candidates.values() if host_key(s.host) == host_key(host)]
    return matches[0] if len(matches) == 1 else None

@dataclass(frozen=True)
class QRResult:
    state: str
    message: str
    identity: str = ''
    serial: str = ''
    address: str = ''

def run_qr_pairing(ticket, adb, pair, cancel, progress=lambda *_: None,
                   scan_timeout=SCAN_SECONDS, connect_timeout=25,
                   clock=time.monotonic, wait=None):
    """adb(args,timeout=...)->(rc,text); pair(address,password)->(rc,text).
    Poll only Android-advertised services, matchmaking by random QR session ID.
    Explicitly verify the paired transport's state instead of trusting connect text.
    """
    pause = wait or cancel.wait
    end = clock() + scan_timeout
    scanned = None
    mdns_ok = False
    while not cancel.is_set() and clock() < end:
        try:
            rc, output = adb(['mdns', 'services'], timeout=4)
        except (OSError, RuntimeError):
            rc, output = 1, ''
        if not rc:
            mdns_ok = True
            matches = pairing_matches(parse_mdns(output), ticket)
            if len(matches) == 1 and clock() < end:
                scanned = matches[0]
                break
            if len(matches) > 1:
                progress('waiting', 'Lebih dari satu layanan cocok. Scan QR hanya dengan satu HP.')
            else:
                progress('waiting', 'Menunggu HP scan QR…')
        else:
            progress('waiting', 'mDNS ADB belum merespons. Masih mencoba…')
        pause(min(.8, max(0, end-clock())))
    if cancel.is_set():
        return QRResult('cancelled', 'Pairing QR dibatalkan.')
    if not scanned:
        msg = ('QR belum terdeteksi. Pastikan scan dari menu Wireless Debugging dan PC/HP satu jaringan.'
               if mdns_ok else 'mDNS ADB tidak merespons. Periksa jaringan lokal dan izin firewall untuk ADB.')
        return QRResult('timeout', msg)

    progress('pairing', 'QR ditemukan · pairing dengan HP…')
    if cancel.is_set():
        return QRResult('cancelled', 'Pairing QR dibatalkan.')
    try:
        rc, output = pair(scanned.address, ticket.password)
    except (OSError, RuntimeError):
        return QRResult('failed', 'ADB gagal memulai pairing. Buat QR baru dan coba lagi.')
    paired, identity = paired_identity(rc, output)
    # Never display the raw pairing output or password.
    if not paired:
        return QRResult('failed' if not cancel.is_set() else 'cancelled',
                        'Pairing belum berhasil. Buat QR baru lalu scan ulang.' if not cancel.is_set()
                        else 'Pairing dibatalkan. Periksa Paired devices di HP jika proses sudah berjalan.')

    progress('connecting', 'Pairing berhasil · menunggu koneksi ADB…')
    end = clock() + connect_timeout
    tried = {}
    last_address = ''
    while not cancel.is_set() and clock() < end:
        try:
            rc, output = adb(['devices','-l'], timeout=5)
            devices = parse_devices(output) if rc == 0 else []
            direct = next((d for d in devices if d.state == 'device' and identity and d.serial == identity), None)
            if direct:
                return QRResult('online', 'Pairing berhasil · perangkat online.', identity, direct.serial, last_address)

            mrc, output = adb(['mdns','services'], timeout=4)
            services = parse_mdns(output) if mrc == 0 else []
            target = matched_connection(services, identity, scanned.host)
            if target:
                last_address = target.address
                hit = online_device(target, devices)
                if hit:
                    return QRResult('online', 'Pairing berhasil · perangkat online.', target.serial, hit.serial, target.address)
                # TLS connect is a different service and port from pairing.
                if target.address != scanned.address and clock() >= tried.get(target.address, 0):
                    tried[target.address] = clock() + 4
                    adb(['connect',target.address], timeout=5)
                    rc, output = adb(['devices','-l'], timeout=5)
                    if rc == 0:
                        hit = online_device(target, parse_devices(output))
                        if hit:
                            return QRResult('online','Pairing berhasil · perangkat online.',target.serial,hit.serial,target.address)
        except (OSError, RuntimeError):
            pass
        pause(min(.8, max(0,end-clock())))

    return QRResult('paired_offline',
                    'Pairing berhasil, tetapi ADB belum online. Cek Wireless Debugging dan alamat koneksi (bukan port pairing).',
                    identity=identity, address=last_address)
