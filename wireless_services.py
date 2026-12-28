"""Wireless ADB discovery: local advertised services only, no port scan."""
from dataclasses import dataclass
import ipaddress,re
from v3_services import endpoint

@dataclass(frozen=True)
class Service:
    name: str
    kind: str
    address: str
    @property
    def host(self):
        return self.address.rsplit(':',1)[0]
    @property
    def serial(self):
        return self.name if self.name.endswith(self.kind) else f'{self.name}.{self.kind}'

@dataclass(frozen=True)
class Device:
    serial: str
    state: str
    model: str
    connection: str

def network_serial(s):
    if not isinstance(s,str): return False
    if s.endswith(('._adb-tls-connect._tcp','._adb._tcp')):return True
    try:
        endpoint(s)
        return True
    except (ValueError,TypeError):return False

def parse_devices(out):
    result=[]
    for line in out.splitlines():
        parts=line.split()
        if len(parts)<2 or line.startswith(('List ','*','adb:','ERROR:')):continue
        serial,state=parts[:2]
        if state not in ('device','offline','unauthorized','recovery','sideload','bootloader','no'):continue
        properties=dict(p.split(':',1) for p in parts[2:] if ':' in p)
        model=properties.get('model',serial).replace('_',' ')
        result.append(Device(serial,state,model,'WiFi' if network_serial(serial) else 'USB'))
    return result

def parse_mdns(out):
    result={}
    for line in out.splitlines():
        parts=line.split()
        if len(parts)<3: continue
        name,kind,addr=parts[:3]
        kind=kind.rstrip('.')
        if kind not in ('_adb-tls-connect._tcp','_adb-tls-pairing._tcp','_adb._tcp'):continue
        try:
            address=endpoint(addr)
            host=address.rsplit(':',1)[0].strip('[]')
            ip=ipaddress.ip_address(host)
            if not (ip.is_private or ip.is_link_local) or ip.is_loopback or ip.is_unspecified:continue
        except (ValueError,TypeError):continue
        item=Service(name,kind,address)
        result[(name,kind,address)]=item
    return list(result.values())

def attached_service(service,devices):
    return any(d.serial in (service.serial,service.address) for d in devices)

def pairing_choices(services,selected=None):
    pairs=[s for s in services if s.kind=='_adb-tls-pairing._tcp']
    if selected:return sorted(pairs,key=lambda s:s.host!=selected.host)
    return pairs
