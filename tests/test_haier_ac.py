"""Tests for the connection/protocol logic in haier_ac.py, against a fake unit on 127.0.0.1."""
import asyncio
import logging
import socket
import threading
import time
import unittest

import support
from fake_unit import FakeUnit
from support import MAC, make_device, wait_until

haier_ac = support.load_haier_ac()


def worker_threads():
    return [t for t in threading.enumerate() if t.name.startswith("haier-ac") and t.is_alive()]


class Base(unittest.TestCase):
    def setUp(self):
        self.devices = []
        self.units = []

    def tearDown(self):
        for d in self.devices:
            d.shutdown()
        for u in self.units:
            u.stop()
        self.assertEqual(worker_threads(), [], "worker threads left running")

    def unit(self, **kwargs):
        u = FakeUnit(**kwargs)
        self.units.append(u)
        return u

    def device(self, port, **kwargs):
        d = make_device(haier_ac, port, **kwargs)
        self.devices.append(d)
        return d

    def record_availability(self, dev):
        seen = []
        dev.callbacks.append(lambda: seen.append(dev.available))
        return seen


# ---------------------------------------------------------------------------
# Pure protocol functions
# ---------------------------------------------------------------------------

class ProtocolBytes(unittest.TestCase):
    def test_constants_match_upstream(self):
        self.assertEqual(haier_ac.QUERY, b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x01\x59')
        self.assertEqual(haier_ac.POWER_ON, b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x02\x5a')
        self.assertEqual(haier_ac.POWER_OFF, b'\xff\xff\x0a\x00\x00\x00\x00\x00\x00\x01\x4d\x03\x5b')

    def test_frame_matches_upstream(self):
        for seq in (0, 1, 200, 255):
            self.assertEqual(haier_ac.build_frame(MAC, seq, haier_ac.QUERY),
                             support.upstream_frame(MAC, seq, haier_ac.QUERY))

    def test_set_command_matches_upstream(self):
        for mode in range(5):
            for fan in range(4):
                for swing in (0, 1):
                    for power in (False, True):
                        for temp in (10, 16, 16.7, 24, 30, 35):
                            self.assertEqual(
                                haier_ac.build_set_command(mode, fan, swing, power, temp),
                                support.upstream_set_command(mode, fan, swing, power, temp),
                            )

    def test_parse_status_matches_upstream(self):
        for kwargs in (
            {},
            dict(cur=8, alt_cur=27, mode=0, fan=3, swing=0, power=0, target=16),
            dict(cur=31, mode=4, fan=0, swing=5, power=3, target=30),
        ):
            frame = support.status_frame(**kwargs)
            expected = support.upstream_parse(frame)
            self.assertIsNotNone(expected)
            self.assertEqual(haier_ac.parse_status(frame[80:]), expected)

    def test_parse_ignores_non_status(self):
        self.assertIsNone(haier_ac.parse_status(support.hello_frame()[80:]))
        self.assertIsNone(haier_ac.parse_status(b"\xff\xff" + b"\x00" * 10))
        self.assertIsNone(haier_ac.parse_status(b""))


class Framing(unittest.TestCase):
    def test_glued_frames(self):
        buf = bytearray(support.hello_frame() + support.status_frame())
        payloads = haier_ac.extract_frames(buf)
        self.assertEqual(payloads, [support.hello_frame()[80:], support.status_payload()])
        self.assertEqual(buf, bytearray())

    def test_split_frame_is_reassembled(self):
        frame = support.status_frame()
        buf = bytearray()
        for piece in (frame[:10], frame[10:79], frame[79:81], frame[81:]):
            self.assertEqual(haier_ac.extract_frames(buf), [])
            buf += piece
        self.assertEqual(haier_ac.extract_frames(buf), [support.status_payload()])
        self.assertEqual(buf, bytearray())

    def test_garbage_before_frame_is_dropped(self):
        buf = bytearray(b"\x01\x02\x03junk\x27" + support.status_frame())
        self.assertEqual(haier_ac.extract_frames(buf), [support.status_payload()])
        self.assertEqual(buf, bytearray())

    def test_garbage_only_keeps_small_tail(self):
        buf = bytearray(b"\x05" * 500)
        self.assertEqual(haier_ac.extract_frames(buf), [])
        self.assertLessEqual(len(buf), 3)

    def test_partial_header_at_end_is_kept(self):
        frame = support.status_frame()
        buf = bytearray(b"junkjunk" + frame[:3])
        self.assertEqual(haier_ac.extract_frames(buf), [])
        buf += frame[3:]
        self.assertEqual(haier_ac.extract_frames(buf), [support.status_payload()])

    def test_frame_then_partial(self):
        buf = bytearray(support.hello_frame() + support.status_frame()[:50])
        self.assertEqual(haier_ac.extract_frames(buf), [support.hello_frame()[80:]])
        self.assertEqual(bytes(buf), support.status_frame()[:50])


# ---------------------------------------------------------------------------
# Against the fake unit
# ---------------------------------------------------------------------------

class Connected(Base):
    def test_connects_queries_and_parses_status(self):
        unit = self.unit()
        dev = self.device(unit.port)
        calls = []
        dev.callbacks.append(lambda: calls.append(1))
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available), "never became available")
        self.assertEqual(dev.cur_temp, 23.0)
        self.assertEqual(dev.trg_temp, 25.0)
        self.assertEqual(dev.mode, 2)
        self.assertEqual(dev.fan, 1)
        self.assertEqual(dev.swing, 1)
        self.assertTrue(dev.power)
        self.assertTrue(calls)
        frame = unit.frames()[0]
        self.assertEqual(frame, support.upstream_frame(MAC, 0, haier_ac.QUERY))

    def test_polls_periodically_without_flooding(self):
        unit = self.unit()
        dev = self.device(unit.port, poll_interval=0.2, stale_timeout=5.0)
        dev.start_background()
        time.sleep(1.1)
        queries = [p for p in unit.payloads() if p == haier_ac.QUERY]
        # one at connect plus one every 0.2 s: about 6
        self.assertGreaterEqual(len(queries), 4)
        self.assertLessEqual(len(queries), 8)
        seqs = [f[75] for f in unit.frames()]
        self.assertEqual(seqs, list(range(len(seqs))))

    def test_glued_hello_and_status(self):
        # only the glued status sent on connect; queries get no reply
        unit = self.unit(on_connect=support.hello_frame() + support.status_frame(cur=19), reply=b"")
        dev = self.device(unit.port, stale_timeout=5.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))
        self.assertEqual(dev.cur_temp, 19.0)

    def test_split_status_reply(self):
        unit = self.unit(split=[50, 79, 90])
        dev = self.device(unit.port, stale_timeout=5.0, poll_interval=5.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available, timeout=3.0))
        self.assertEqual(dev.trg_temp, 25.0)

    def test_unknown_frames_ignored_without_warnings(self):
        unknown = support.unit_frame(b"\xff\xff\x01\x02")
        junk = b"\x01\x02noise"
        unit = self.unit(on_connect=junk + support.hello_frame() + unknown)
        dev = self.device(unit.port, stale_timeout=5.0)
        logger = logging.getLogger(haier_ac.__name__)
        with self.assertNoLogs(logger, level="WARNING"):
            dev.start_background()
            self.assertTrue(wait_until(lambda: dev.available))
            time.sleep(0.3)
        self.assertEqual(dev.cur_temp, 23.0)


class Disconnects(Base):
    def test_closed_connection_marks_unavailable_and_recovers(self):
        unit = self.unit()
        # long poll and stale times: only the read path may notice the close
        dev = self.device(unit.port, stale_timeout=10.0, poll_interval=10.0)
        seen = self.record_availability(dev)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))
        unit.close_clients()
        self.assertTrue(wait_until(lambda: False in seen, timeout=0.5),
                        "closed connection not noticed quickly")
        self.assertTrue(wait_until(lambda: dev.available and seen[-1] is True, timeout=2.0),
                        "did not recover")
        self.assertGreaterEqual(unit.accepts, 2)

    def test_no_spin_when_unit_keeps_closing(self):
        unit = self.unit(mode="close_after_hello")
        # long poll and stale times: only the empty read may end each session
        dev = self.device(unit.port, stale_timeout=10.0, poll_interval=10.0)
        dev.start_background()
        time.sleep(1.5)
        # back-off 0.1, 0.2, 0.4, 0.4 ... -> about 5 attempts in 1.5 s
        self.assertGreaterEqual(unit.accepts, 2, "did not reconnect")
        self.assertLessEqual(unit.accepts, 8, "reconnects too fast (spinning)")
        self.assertFalse(dev.available)

    def test_backoff_is_capped(self):
        unit = self.unit(mode="close_now")
        dev = self.device(unit.port, backoff_initial=0.05, backoff_max=0.2, stale_timeout=5.0)
        dev.start_background()
        time.sleep(2.0)
        # capped: 0.05, 0.1, 0.2, 0.2, ... -> about 11; uncapped doubling -> about 5
        self.assertGreaterEqual(unit.accepts, 8)
        self.assertLessEqual(unit.accepts, 16)

    def test_backoff_resets_after_good_reply(self):
        unit = self.unit(mode="close_after_hello")
        dev = self.device(unit.port, backoff_initial=0.1, backoff_max=1.0, stale_timeout=5.0)
        dev.start_background()
        # delays 0.1, 0.2, 0.4, 0.8 -> 5 accepts after about 1.5 s; the next delay is 1.0
        self.assertTrue(wait_until(lambda: unit.accepts >= 5, timeout=4.0))
        unit.mode = "status_then_close"
        n = unit.accepts
        self.assertTrue(wait_until(lambda: unit.accepts >= n + 2, timeout=4.0))
        gap = unit.accept_times[n + 1] - unit.accept_times[n]
        self.assertLess(gap, 0.6, "back-off was not reset after a good reply")

    def test_first_connect_refused_then_unit_appears(self):
        port = support.free_port()
        dev = self.device(port)
        dev.start_background()
        time.sleep(1.2)
        self.assertGreaterEqual(dev.connect_attempts, 2)
        self.assertLessEqual(dev.connect_attempts, 8)
        self.assertFalse(dev.available)
        self.unit(port=port)
        self.assertTrue(wait_until(lambda: dev.available, timeout=3.0), "did not recover")

    def test_unit_that_never_answers_is_dropped_and_retried(self):
        unit = self.unit(mode="silent")
        dev = self.device(unit.port, stale_timeout=0.6, poll_interval=0.2)
        seen = self.record_availability(dev)
        dev.start_background()
        time.sleep(2.0)
        self.assertGreaterEqual(unit.accepts, 2, "silent connection never given up")
        self.assertLessEqual(unit.accepts, 5)
        self.assertNotIn(True, seen)
        self.assertFalse(dev.available)

    def test_receive_buffer_is_capped(self):
        header = bytearray(support.unit_frame(b""))
        header[79] = 255
        unit = self.unit(on_connect=bytes(header) + b"\x00" * 100, reply=b"")
        dev = self.device(unit.port, max_buffer=100, stale_timeout=5.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: unit.accepts >= 2, timeout=2.0),
                        "oversized buffer did not drop the connection")


class Sending(Base):
    def test_send_when_not_connected_raises(self):
        dev = self.device(support.free_port())
        with self.assertRaises(haier_ac.HaierConnectionError):
            dev.apply_blocking(force_on=True)
        with self.assertRaises(haier_ac.HaierConnectionError):
            dev.turn_off_blocking()
        with self.assertRaises(haier_ac.HaierConnectionError):
            asyncio.run(dev.apply())
        with self.assertRaises(haier_ac.HaierConnectionError):
            asyncio.run(dev.turn_off())

    def test_failed_send_raises_marks_lost_and_is_not_resent(self):
        unit = self.unit()
        # long poll: the failed send itself must end the session, not the next poll
        dev = self.device(unit.port, stale_timeout=10.0, poll_interval=10.0)
        seen = self.record_availability(dev)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))

        class Broken:
            def __init__(self, real):
                self.real = real

            def sendall(self, data):
                raise OSError("simulated send failure")

            def shutdown(self, how):
                self.real.shutdown(how)

            def close(self):
                self.real.close()

        with dev._lock:
            dev._sock = Broken(dev._sock)
        dev.trg_temp = 18
        with self.assertRaises(haier_ac.HaierConnectionError):
            dev.apply_blocking()
        self.assertTrue(wait_until(lambda: False in seen, timeout=0.5), "loss not noticed")
        self.assertTrue(wait_until(lambda: seen[-1] is True, timeout=2.0), "did not recover")
        time.sleep(0.4)
        self.assertEqual({p for p in unit.payloads()}, {haier_ac.QUERY},
                         "a state-changing command was re-sent after reconnect")

    def test_commands_bytes(self):
        unit = self.unit()
        dev = self.device(unit.port, stale_timeout=5.0, poll_interval=5.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))
        dev.power = False
        dev.mode, dev.fan, dev.swing, dev.trg_temp = 1, 2, 0, 22.0
        asyncio.run(dev.apply(force_on=True))
        asyncio.run(dev.turn_off())
        self.assertTrue(wait_until(lambda: len(unit.payloads()) >= 4))
        self.assertEqual(unit.payloads()[1:4], [
            haier_ac.POWER_ON,
            support.upstream_set_command(1, 2, 0, True, 22.0),
            haier_ac.POWER_OFF,
        ])
        self.assertFalse(dev.power)


class Stopping(Base):
    def test_stop_ends_threads_and_closes_socket(self):
        unit = self.unit()
        dev = self.device(unit.port)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))
        start = time.monotonic()
        asyncio.run(dev.stop())
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(worker_threads(), [])
        self.assertTrue(wait_until(lambda: unit.open_connections == 0, timeout=1.0))
        self.assertFalse(dev.available)
        with self.assertRaises(haier_ac.HaierConnectionError):
            dev.turn_off_blocking()

    def test_stop_during_backoff(self):
        dev = self.device(support.free_port(), backoff_initial=5.0, backoff_max=5.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.connect_attempts >= 1, timeout=2.0))
        time.sleep(0.4)
        start = time.monotonic()
        self.assertTrue(dev.shutdown())
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertEqual(worker_threads(), [])

    def test_stop_while_unit_silent(self):
        unit = self.unit(mode="silent")
        dev = self.device(unit.port, stale_timeout=30.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: unit.accepts >= 1))
        self.assertTrue(dev.shutdown())
        self.assertEqual(worker_threads(), [])
        self.assertTrue(wait_until(lambda: unit.open_connections == 0, timeout=1.0))

    def test_no_callbacks_after_stop(self):
        unit = self.unit()
        dev = self.device(unit.port, poll_interval=5.0, stale_timeout=10.0)
        dev.start_background()
        self.assertTrue(wait_until(lambda: dev.available))
        time.sleep(0.1)
        calls = []
        dev.callbacks.append(lambda: calls.append(1))
        dev.shutdown()
        time.sleep(0.2)
        self.assertEqual(calls, [], "callback fired during or after stop")


if __name__ == "__main__":
    unittest.main()
