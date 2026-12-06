"""A fake Haier unit on 127.0.0.1 that speaks just enough of the protocol for the tests."""
import socket
import threading
import time

import support

QUERY = b"\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x01\x59"


class FakeUnit:
    """Listens on 127.0.0.1 and plays an air conditioner.

    mode (changeable while running):
      "normal"            send on_connect bytes, answer each status query with reply
      "close_after_hello" send on_connect bytes, then close the connection
      "status_then_close" send hello + status glued, then close
      "silent"            accept and never send anything
      "close_now"         accept and close at once
    split: send each query reply in pieces with a pause in between.
    """

    def __init__(self, port=0, mode="normal", on_connect=None, reply=None, split=None):
        self.mode = mode
        self.on_connect = support.hello_frame() if on_connect is None else on_connect
        self.reply = support.status_frame() if reply is None else reply
        self.split = split  # list of cut positions, e.g. [50, 90]
        self.accept_times = []
        self.received = []  # (raw frame bytes, payload) from the client
        self._conns = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind(("127.0.0.1", port))
        self._listener.listen(8)
        self._listener.settimeout(0.05)
        self.port = self._listener.getsockname()[1]
        t = threading.Thread(target=self._accept_loop, name="fake-unit-accept", daemon=True)
        t.start()
        self._threads.append(t)

    # -- public helpers -----------------------------------------------------

    @property
    def accepts(self):
        with self._lock:
            return len(self.accept_times)

    @property
    def open_connections(self):
        with self._lock:
            return len(self._conns)

    def payloads(self):
        with self._lock:
            return [p for _, p in self.received]

    def frames(self):
        with self._lock:
            return [f for f, _ in self.received]

    def close_clients(self):
        with self._lock:
            conns = list(self._conns)
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def stop(self):
        self._stop.set()
        try:
            self._listener.close()
        except OSError:
            pass
        self.close_clients()
        for t in self._threads:
            t.join(2.0)

    # -- internals ----------------------------------------------------------

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self._lock:
                self.accept_times.append(time.monotonic())
                self._conns.append(conn)
            t = threading.Thread(target=self._serve, args=(conn,), name="fake-unit-conn", daemon=True)
            t.start()
            self._threads.append(t)

    def _send_reply(self, conn):
        data = self.reply
        if not self.split:
            conn.sendall(data)
            return
        last = 0
        for cut in self.split:
            conn.sendall(data[last:cut])
            last = cut
            time.sleep(0.15)
        conn.sendall(data[last:])

    def _serve(self, conn):
        conn.settimeout(0.05)
        buf = bytearray()
        try:
            mode = self.mode
            if mode == "close_now":
                return
            if mode == "status_then_close":
                conn.sendall(support.hello_frame() + self.reply)
                time.sleep(0.05)
                return
            if mode != "silent" and self.on_connect:
                conn.sendall(self.on_connect)
            if mode == "close_after_hello":
                # read what the client sent first, so closing sends FIN (an empty
                # read on the client) rather than a reset
                end = time.monotonic() + 0.1
                while time.monotonic() < end:
                    try:
                        if not conn.recv(4096):
                            break
                    except socket.timeout:
                        continue
                conn.shutdown(socket.SHUT_RDWR)
                return
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    return
                buf += chunk
                while len(buf) >= 80 and len(buf) >= 80 + buf[79]:
                    total = 80 + buf[79]
                    frame = bytes(buf[:total])
                    del buf[:total]
                    payload = frame[80:]
                    with self._lock:
                        self.received.append((frame, payload))
                    if self.mode == "normal" and payload == QUERY:
                        self._send_reply(conn)
        except OSError:
            return
        finally:
            with self._lock:
                if conn in self._conns:
                    self._conns.remove(conn)
            try:
                conn.close()
            except OSError:
                pass
