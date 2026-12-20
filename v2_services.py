"""Small, UI-independent helpers. No network calls or external dependencies."""
from dataclasses import dataclass, field
from pathlib import Path
import json, os, re, time, uuid
from typing import Tuple, Any

@dataclass
class TransferJob:
    source: Any
    destination: Any
    files: Tuple[str, ...]
    policy: str = "abort"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: str = "Queued"
    progress: str = "0%"
    message: str = ""
    speed: str = "—"
    eta: str = "—"
    move: bool = False

def read_json(path):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}

def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)

def parse_battery(text):
    fields = dict(re.findall(r"^\s*([\w ]+):\s*(-?\d+)\s*$", text, flags=re.M))
    level = fields.get("level")
    temp = fields.get("temperature")
    return (f"{int(level)}%" if level is not None else "—",
            f"{int(temp)/10:.1f} °C" if temp is not None else "—")

def parse_free_storage(text):
    for line in reversed(text.splitlines()):
        fields = line.split()
        if len(fields) >= 6 and fields[3].isdigit() and "/" in fields[-1]:
            return f"{int(fields[3]) / 1048576:.1f} GB"
    return "—"

def eta_text(done, total, speed):
    if not total or not speed or speed <= 0 or done is None: return "—"
    seconds = max(0, int((total-done)/speed))
    return f"{seconds//3600:d}:{seconds%3600//60:02d}:{seconds%60:02d}" if seconds >= 3600 else f"{seconds//60:d}:{seconds%60:02d}"

def is_network_serial(serial):
    # Only explicitly remembered online ADB endpoints; not arbitrary scanning.
    if not isinstance(serial, str): return False
    return bool(re.fullmatch(r"(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]):[0-9]{1,5}", serial)
                and 0 < int(serial.rsplit(":",1)[1]) <= 65535)

def reconnect_delay(attempt):
    return min(120, 5 * 2 ** min(max(0,attempt), 5))

def package_name_ok(value):
    return bool(re.fullmatch(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*", value or ""))

def append_history(path, event, device="", status="OK"):
    # No commands, pairing code, file path or clipboard contents.
    history = read_json(path).get("events", [])
    if not isinstance(history,list): history = []
    history.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": str(event)[:100],
                    "device": str(device)[:100], "status": str(status)[:40]})
    write_json(path, {"events":history[-500:]})
