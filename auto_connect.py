"""Reconnect authorized Android Wireless Debugging devices using fresh mDNS only.

No network scans, credentials, automatic pairing, ADB server restarts or stored
connection ports. ADB remains responsible for Android's authentication.
"""
from dataclasses import dataclass
from wireless_services import parse_devices, parse_mdns
from v2_services import reconnect_delay

TLS = '_adb-tls-connect._tcp'

def unique_services(services):
    groups = {}
    for s in services:
        if s.kind == TLS:
            groups.setdefault(s.serial, {})[s.address] = s
    return {k: next(iter(v.values())) for k,v in groups.items() if len(v) == 1}

def online_device(service, devices):
    return next((d for d in devices if d.state == 'device' and d.serial in
                 (service.serial, service.address)), None)

def read_services(adb):
    rc, out = adb(['mdns', 'services'], timeout=10)
    return parse_mdns(out) if not rc else []

def read_devices(adb):
    rc, out = adb(['devices', '-l'], timeout=10)
    if rc:
        raise RuntimeError(out or 'ADB devices gagal')
    return parse_devices(out)

@dataclass
class ConnectResult:
    service: object
    address: str
    online: bool
    message: str

def connect_address(adb, address, service=None):
    rc, msg = adb(['connect', address], timeout=6)
    try:
        devices = read_devices(adb)
    except RuntimeError as exc:
        return ConnectResult(service, address, False, str(exc))
    if not service:
        matches=[s for s in unique_services(read_services(adb)).values() if s.address==address]
        if len(matches)==1:service=matches[0]
    online = (online_device(service, devices) is not None if service else
              any(d.state == 'device' and d.serial == address for d in devices))
    return ConnectResult(service, address, online, msg or ('Online' if online else 'Belum online'))

def connect_fresh(adb, identity):
    """Resolve the selected identity again, never use a cached address.
    If the advertised port changes during an attempt, retry the new port once.
    """
    service = unique_services(read_services(adb)).get(identity)
    if not service:
        return ConnectResult(None, '', False, 'Iklan koneksi belum tersedia/ambigu. Cek Wireless Debugging.')
    if online_device(service, read_devices(adb)):
        return ConnectResult(service, service.address, True, 'Sudah online')
    result = connect_address(adb, service.address, service)
    if not result.online:
        newer = unique_services(read_services(adb)).get(identity)
        if newer and newer.address != service.address:
            return connect_address(adb, newer.address, newer)
    return result

class AutoConnect:
    def __init__(self, known=(), paused=()):
        self.known = {s for s in known if isinstance(s,str) and s.endswith('.'+TLS)}
        self.paused = {s for s in paused if isinstance(s,str) and s in self.known}
        self.retries = {}  # identity -> (address, attempts, next_attempt)
        self.errors = {}
    def observe(self, devices, services):
        for d in devices:
            if d.state == 'device' and d.serial.endswith('.'+TLS):
                self.known.add(d.serial)
        for identity,s in unique_services(services).items():
            if online_device(s,devices):
                self.known.add(identity)
                self.retries.pop(identity,None)
                self.errors.pop(identity,None)
    def remember(self, identity):
        if identity and identity.endswith('.'+TLS):
            self.known.add(identity)
            self.paused.discard(identity)
            self.retries.pop(identity,None)
            self.errors.pop(identity,None)
    def pause(self, identity):
        if identity in self.known:
            self.paused.add(identity)
    def candidate(self, devices, services, now):
        candidates=unique_services(services)
        for identity,s in sorted(candidates.items(),key=lambda pair:(self.retries.get(pair[0],('',0,0))[2],pair[0])):
            if identity not in self.known or identity in self.paused or online_device(s,devices):
                continue
            address, attempts, next_at = self.retries.get(identity, ('',0,0))
            if address != s.address:
                attempts,next_at = 0,0
            if now >= next_at:
                self.retries[identity]=(s.address,attempts+1,now+reconnect_delay(attempts))
                return s
        return None
    def status(self, identity):
        if identity in self.paused:
            return 'Auto reconnect dijeda'
        if identity not in self.known:
            return 'Terdeteksi · Connect / Pair'
        return 'Menunggu / retry otomatis' if identity in self.errors else 'Siap auto-connect'
