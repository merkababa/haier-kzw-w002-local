import logging
import socket
import struct
import threading
import asyncio
import time

_LOGGER = logging.getLogger(__name__)

class HaierAC:
    def __init__(self, ip, mac, hass):
        self.ip = ip
        self.port = 56800
        self.mac = mac.replace(":", "").upper()
        self.hass = hass
        self._sock = None
        self._seq = 0
        self._running = False
        self.callbacks = []
        
        # State
        self.power = False
        self.cur_temp = 20.0
        self.trg_temp = 24.0
        self.mode = 1 
        self.fan = 3
        self.swing = 0
        self._last_query = 0

    async def start(self):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self._connect)

    def _connect(self):
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(5)
            self._sock.connect((self.ip, self.port))
            self._running = True
            threading.Thread(target=self._listen, daemon=True).start()
            threading.Thread(target=self._heartbeat, daemon=True).start()
            self._send_query()
        except Exception as e:
            _LOGGER.error("Connect error: %s", e)

    def _send_query(self):
        self._send_command_raw(b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x01\x59')

    def _heartbeat(self):
        while self._running:
            if time.time() - self._last_query > 15:
                self._send_query()
                self._last_query = time.time()
            time.sleep(5)

    def _send_command_raw(self, payload):
        if not self._sock: return
        try:
            h = bytearray(80)
            h[2:4] = b'\x27\x14'
            h[40:52] = self.mac.encode('ascii')
            h[75] = self._seq
            h[79] = len(payload)
            self._sock.sendall(bytes(h) + payload)
            self._seq = (self._seq + 1) % 256
        except: pass

    def _listen(self):
        while self._running:
            try:
                data = self._sock.recv(1024)
                if len(data) < 80 or data[2:4] != b'\x27\x15': continue
                p_len = data[79]
                payload = data[80:80+p_len]
                if len(payload) >= 35 and payload[0:2] == b'\xff\xff':
                    self.cur_temp = float(payload[13] if payload[13] > 10 else payload[15])
                    self.trg_temp = float(payload[35] + 16)
                    self.mode = int(payload[23])
                    self.fan = int(payload[25])
                    self.swing = 1 if payload[27] > 0 else 0
                    self.power = (payload[29] & 0x01) == 0x01
                    
                    for cb in self.callbacks:
                        self.hass.add_job(cb)
            except: continue

    async def apply(self, force_on=False):
        loop = asyncio.get_running_loop()
        def _exec():
            if force_on and not self.power:
                self._send_command_raw(b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x02\x5a')
                time.sleep(0.3)
                self.power = True

            cmd = bytearray(b'\xff\xff\x22\x00\x00\x00\x00\x00\x00\x01\x4d\x5f')
            cmd += b'\x00' * 10
            cmd += struct.pack('BB', 0, self.mode)
            cmd += struct.pack('BB', 0, self.fan)
            cmd += struct.pack('BB', 0, 1 if self.swing else 0)
            cmd += struct.pack('BB', 0, 0x01 if self.power else 0x00)
            cmd += b'\x00\x00\x00\x00'
            
            # Safe temperature limits (16 to 30)
            safe_temp = max(16, min(30, int(self.trg_temp)))
            cmd += struct.pack('BB', 0, safe_temp - 16)
            
            inner_chk = sum(cmd[2:]) % 256
            cmd.append(inner_chk)
            self._send_command_raw(bytes(cmd))
        await loop.run_in_executor(None, _exec)

    async def turn_off(self):
        loop = asyncio.get_running_loop()
        def _exec():
            self._send_command_raw(b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x03\x5b')
            self.power = False
        await loop.run_in_executor(None, _exec)

    async def stop(self):
        self._running = False
        if self._sock: self._sock.close()