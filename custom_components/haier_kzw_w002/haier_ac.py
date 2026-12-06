"""Local TCP client for older Haier air conditioners (SmartAir2 protocol, port 56800).

Kept free of Home Assistant imports so it can be unit-tested on its own.

Patched from ddnlv/haier-kzw-w002-local @ be77785 (MIT): one worker thread owns the
connection, reconnects with back-off, frames the byte stream by the header's length
byte, and reports send failures to the caller instead of swallowing them.
Protocol bytes are unchanged from upstream.
"""
import asyncio
import logging
import socket
import struct
import threading
import time

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 56800
HEADER_LEN = 80
MAGIC_IN = b"\x27\x15"   # header bytes 2-3 of frames from the unit
MAGIC_OUT = b"\x27\x14"  # header bytes 2-3 of frames to the unit
RECV_SIZE = 1024

QUERY = b"\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x01\x59"
POWER_ON = b"\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x02\x5a"
POWER_OFF = b"\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x03\x5b"


class HaierConnectionError(Exception):
    """The air conditioner is not connected, or a command could not be sent."""


def build_frame(mac, seq, payload):
    """Wrap a payload in the 80-byte header (same layout as upstream)."""
    h = bytearray(HEADER_LEN)
    h[2:4] = MAGIC_OUT
    h[40:52] = mac.encode("ascii")
    h[75] = seq
    h[79] = len(payload)
    return bytes(h) + payload


def build_set_command(mode, fan, swing, power, trg_temp):
    """The full-state set command (byte-identical to upstream apply())."""
    cmd = bytearray(b"\xff\xff\x22\x00\x00\x00\x00\x00\x00\x01\x4d\x5f")
    cmd += b"\x00" * 10
    cmd += struct.pack("BB", 0, mode)
    cmd += struct.pack("BB", 0, fan)
    cmd += struct.pack("BB", 0, 1 if swing else 0)
    cmd += struct.pack("BB", 0, 0x01 if power else 0x00)
    cmd += b"\x00\x00\x00\x00"
    safe_temp = max(16, min(30, int(trg_temp)))  # safe temperature limits (16 to 30)
    cmd += struct.pack("BB", 0, safe_temp - 16)
    cmd.append(sum(cmd[2:]) % 256)
    return bytes(cmd)


def parse_status(payload):
    """Decode a status reply payload at upstream's offsets; None if it is not one.

    Upstream accepted 35-byte payloads but then read index 35; 36 bytes are needed.
    """
    if len(payload) < 36 or payload[0:2] != b"\xff\xff":
        return None
    return {
        "cur_temp": float(payload[13] if payload[13] > 10 else payload[15]),
        "trg_temp": float(payload[35] + 16),
        "mode": int(payload[23]),
        "fan": int(payload[25]),
        "swing": 1 if payload[27] > 0 else 0,
        "power": (payload[29] & 0x01) == 0x01,
    }


def extract_frames(buf):
    """Remove every complete unit frame from buf (a bytearray); return their payloads.

    A frame is an 80-byte header whose bytes 2-3 are 27 15 and whose byte 79 is the
    payload length. Bytes before a header are dropped; an incomplete frame stays in buf.
    """
    payloads = []
    while True:
        idx = buf.find(MAGIC_IN, 2)
        if idx < 0:
            if len(buf) > 3:  # keep a possible header start ("xx xx 27")
                del buf[:-3]
            return payloads
        if idx > 2:
            del buf[: idx - 2]
        if len(buf) < HEADER_LEN:
            return payloads
        total = HEADER_LEN + buf[79]
        if len(buf) < total:
            return payloads
        payloads.append(bytes(buf[HEADER_LEN:total]))
        del buf[:total]


class HaierAC:
    def __init__(
        self,
        ip,
        mac,
        hass=None,
        *,
        port=DEFAULT_PORT,
        connect_timeout=5.0,
        tick=1.0,
        poll_interval=15.0,
        stale_timeout=60.0,
        backoff_initial=5.0,
        backoff_max=300.0,
        max_buffer=4096,
        power_on_delay=0.3,
        join_timeout=10.0,
    ):
        self.ip = ip
        self.port = port
        self.mac = mac.replace(":", "").upper()
        self.hass = hass
        self.callbacks = []

        self._connect_timeout = connect_timeout
        self._tick = tick  # socket timeout: how often the worker wakes up
        self._poll_interval = poll_interval
        self._stale_timeout = stale_timeout  # no frame at all for this long = dead link
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self._max_buffer = max_buffer
        self._power_on_delay = power_on_delay
        self._join_timeout = join_timeout

        self._lock = threading.Lock()  # guards _sock and _seq
        self._sock = None
        self._seq = 0
        self._stop_event = threading.Event()
        self._thread = None
        self._problem_logged = False
        self.connect_attempts = 0

        # State (same defaults as upstream)
        self.available = False
        self.power = False
        self.cur_temp = 20.0
        self.trg_temp = 24.0
        self.mode = 1
        self.fan = 3
        self.swing = 0

    # -- lifecycle ------------------------------------------------------------

    async def start(self):
        self.start_background()

    def start_background(self):
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"haier-ac-{self.mac}", daemon=True
        )
        self._thread.start()

    async def stop(self):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.shutdown)

    def shutdown(self):
        """Stop the worker, close the socket; True if the thread has ended."""
        self._stop_event.set()
        with self._lock:
            sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)  # wakes a blocked recv()
            except OSError:
                pass
        thread = self._thread
        if thread is not None:
            thread.join(self._join_timeout)
            if thread.is_alive():
                _LOGGER.error("Haier AC %s: worker thread did not stop in time", self.ip)
                return False
        self._thread = None
        self.available = False
        return True

    # -- worker ---------------------------------------------------------------

    def _run(self):
        delay = self._backoff_initial
        while not self._stop_event.is_set():
            sock = self._open()
            if sock is not None and self._session(sock):
                delay = self._backoff_initial
            if self._stop_event.wait(delay):
                break
            delay = min(delay * 2, self._backoff_max)

    def _open(self):
        self.connect_attempts += 1
        try:
            sock = socket.create_connection((self.ip, self.port), timeout=self._connect_timeout)
        except OSError as err:
            self._log_problem("cannot connect to %s:%s: %s", self.ip, self.port, err)
            return None
        sock.settimeout(self._tick)
        with self._lock:
            if self._stop_event.is_set():
                sock.close()
                return None
            self._sock = sock
            self._seq = 0
        return sock

    def _session(self, sock):
        """Talk to the unit until the link fails; True if a status reply arrived."""
        buf = bytearray()
        got_status = False
        try:
            self._send_frame(QUERY)
            last_query = last_rx = time.monotonic()
            while not self._stop_event.is_set():
                now = time.monotonic()
                if now - last_rx > self._stale_timeout:
                    self._log_problem("no data from %s for %.0f s", self.ip, now - last_rx)
                    break
                if now - last_query >= self._poll_interval:
                    self._send_frame(QUERY)
                    last_query = now
                try:
                    chunk = sock.recv(RECV_SIZE)
                except TimeoutError:
                    continue
                if not chunk:
                    self._log_problem("connection to %s closed by the unit", self.ip)
                    break
                buf += chunk
                payloads = extract_frames(buf)
                if payloads:
                    last_rx = time.monotonic()
                for payload in payloads:
                    if self._apply_status(payload):
                        got_status = True
                if len(buf) > self._max_buffer:
                    self._log_problem("receive buffer from %s too large, reconnecting", self.ip)
                    break
        except HaierConnectionError:
            pass  # _send_frame already marked the link lost and logged it
        except OSError as err:
            self._log_problem("connection to %s failed: %s", self.ip, err)
        finally:
            self._drop(sock)
            self._set_available(False)
        return got_status

    def _apply_status(self, payload):
        state = parse_status(payload)
        if state is None:
            return False  # hello or another frame this code does not understand
        self.cur_temp = state["cur_temp"]
        self.trg_temp = state["trg_temp"]
        self.mode = state["mode"]
        self.fan = state["fan"]
        self.swing = state["swing"]
        self.power = state["power"]
        if self._problem_logged:
            _LOGGER.info("Haier AC %s: connected", self.ip)
            self._problem_logged = False
        self.available = True
        self._notify()
        return True

    def _drop(self, sock):
        with self._lock:
            if self._sock is sock:
                self._sock = None
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def _set_available(self, value):
        if self.available != value:
            self.available = value
            self._notify()

    def _notify(self):
        if self._stop_event.is_set():
            return
        for cb in list(self.callbacks):
            try:
                if self.hass is not None:
                    self.hass.add_job(cb)
                else:
                    cb()
            except Exception:  # a broken listener must not kill the worker
                _LOGGER.exception("Haier AC %s: state callback failed", self.ip)

    def _log_problem(self, msg, *args):
        """Warn once per outage; repeat attempts go to debug so the log is not flooded."""
        if self._stop_event.is_set():
            return  # shutting down: closed sockets are expected
        if self._problem_logged:
            _LOGGER.debug("Haier AC: " + msg, *args)
        else:
            _LOGGER.warning("Haier AC: " + msg, *args)
            self._problem_logged = True

    # -- sending --------------------------------------------------------------

    def _send_frame(self, payload):
        """Send one frame; raise HaierConnectionError (and mark the link lost) on failure."""
        with self._lock:
            sock = self._sock
            if sock is None:
                raise HaierConnectionError(f"Air conditioner at {self.ip} is not connected")
            try:
                sock.sendall(build_frame(self.mac, self._seq, payload))
            except OSError as err:
                self._sock = None
                try:
                    sock.shutdown(socket.SHUT_RDWR)  # the worker notices and reconnects
                except OSError:
                    pass
                self._log_problem("sending to %s failed: %s", self.ip, err)
                raise HaierConnectionError(
                    f"Sending to the air conditioner at {self.ip} failed: {err}"
                ) from err
            self._seq = (self._seq + 1) % 256

    def apply_blocking(self, force_on=False):
        if force_on and not self.power:
            self._send_frame(POWER_ON)
            time.sleep(self._power_on_delay)
            self.power = True
        self._send_frame(
            build_set_command(self.mode, self.fan, self.swing, self.power, self.trg_temp)
        )

    def turn_off_blocking(self):
        self._send_frame(POWER_OFF)
        self.power = False

    async def apply(self, force_on=False):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.apply_blocking, force_on)

    async def turn_off(self):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.turn_off_blocking)
