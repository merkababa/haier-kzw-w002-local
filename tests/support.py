"""Shared helpers for the tests: module loading, upstream reference code, waiting."""
import importlib.util
import os
import socket
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_DIR = os.path.join(ROOT, "custom_components", "haier_kzw_w002")

MAC = "001122AABBCC"


def load_haier_ac():
    """Load haier_ac.py on its own (it must not import homeassistant)."""
    name = "haier_ac"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, os.path.join(PKG_DIR, "haier_ac.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def wait_until(predicate, timeout=3.0, interval=0.01):
    """Poll predicate until it is truthy or timeout passes; return its last value."""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


def free_port():
    """A localhost port with nothing listening on it (connections are refused)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


FAST = dict(
    connect_timeout=0.3,
    tick=0.02,
    poll_interval=0.3,
    stale_timeout=1.0,
    backoff_initial=0.1,
    backoff_max=0.4,
    power_on_delay=0.01,
    join_timeout=2.0,
)


def make_device(module, port, hass=None, **overrides):
    opts = dict(FAST)
    opts.update(overrides)
    return module.HaierAC("127.0.0.1", MAC, hass, port=port, **opts)


# ---------------------------------------------------------------------------
# Upstream reference code (ddnlv/haier-kzw-w002-local @ be77785), copied
# verbatim in logic so the patched code can be compared byte for byte.
# ---------------------------------------------------------------------------

def upstream_frame(mac, seq, payload):
    """Upstream HaierAC._send_command_raw framing (haier_ac.py:59-64)."""
    h = bytearray(80)
    h[2:4] = b'\x27\x14'
    h[40:52] = mac.encode('ascii')
    h[75] = seq
    h[79] = len(payload)
    return bytes(h) + payload


def upstream_set_command(mode, fan, swing, power, trg_temp):
    """Upstream HaierAC.apply set command (haier_ac.py:95-108)."""
    import struct
    cmd = bytearray(b'\xff\xff\x22\x00\x00\x00\x00\x00\x00\x01\x4d\x5f')
    cmd += b'\x00' * 10
    cmd += struct.pack('BB', 0, mode)
    cmd += struct.pack('BB', 0, fan)
    cmd += struct.pack('BB', 0, 1 if swing else 0)
    cmd += struct.pack('BB', 0, 0x01 if power else 0x00)
    cmd += b'\x00\x00\x00\x00'
    safe_temp = max(16, min(30, int(trg_temp)))
    cmd += struct.pack('BB', 0, safe_temp - 16)
    inner_chk = sum(cmd[2:]) % 256
    cmd.append(inner_chk)
    return bytes(cmd)


def upstream_parse(data):
    """Upstream HaierAC._listen parsing of one recv() (haier_ac.py:72-81)."""
    if len(data) < 80 or data[2:4] != b'\x27\x15':
        return None
    p_len = data[79]
    payload = data[80:80 + p_len]
    if len(payload) >= 35 and payload[0:2] == b'\xff\xff':
        return {
            "cur_temp": float(payload[13] if payload[13] > 10 else payload[15]),
            "trg_temp": float(payload[35] + 16),
            "mode": int(payload[23]),
            "fan": int(payload[25]),
            "swing": 1 if payload[27] > 0 else 0,
            "power": (payload[29] & 0x01) == 0x01,
        }
    return None


# ---------------------------------------------------------------------------
# Frames the fake unit sends
# ---------------------------------------------------------------------------

def unit_frame(payload, mac=MAC):
    """A frame as the unit sends it: 80-byte header 00 00 27 15, MAC at offset 40."""
    h = bytearray(80)
    h[2:4] = b'\x27\x15'
    h[40:52] = mac.encode('ascii')
    h[79] = len(payload)
    return bytes(h) + payload


def hello_frame():
    """The unasked 99-byte frame the real units send (80-byte header + 19 bytes)."""
    payload = bytes([0x01, 0x02, 0x03]) + b"\x00" * 16
    frame = unit_frame(payload)
    assert len(frame) == 99
    return frame


def status_payload(cur=23, alt_cur=0, mode=2, fan=1, swing=1, power=1, target=25, length=37):
    """A status reply payload laid out at the offsets upstream reads."""
    p = bytearray(length)
    p[0:2] = b"\xff\xff"
    p[2] = 0x22
    p[13] = cur
    p[15] = alt_cur
    p[23] = mode
    p[25] = fan
    p[27] = swing
    p[29] = power
    p[35] = target - 16
    return bytes(p)


def status_frame(**kwargs):
    return unit_frame(status_payload(**kwargs))
