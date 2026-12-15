"""Tests for scripts/csi_receiver.py — synthetic ADR-018 frames only.

Frame layout per upstream firmware README (ADR-018):
  0: magic 0xC5110001 | 4: node_id u8 | 5: n_antennas u8
  6: n_subcarriers u16 LE | 8: freq_mhz u32 LE | 12: seq u32 LE
  16: rssi i8 | 17: noise i8 | 18: ppdu u8 | 19: flags u8
  20: I/Q signed-byte pairs (n_ant * n_sub * 2 bytes)
"""

import io
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import csi_receiver as rx


def make_frame(node_id=1, n_ant=1, iq=None, seq=7, freq=2412, rssi=-42):
    """iq: list of (i, q) int8 tuples, length n_ant*n_sub."""
    n_sub = len(iq) // n_ant
    header = struct.pack(
        "<I BB H I I b b B B",
        0xC5110001,
        node_id,
        n_ant,
        n_sub,
        freq,
        seq,
        rssi,
        -90,
        0,
        0,
    )
    assert len(header) == 20
    payload = bytes((v & 0xFF) for pair in iq for v in pair)
    return header + payload


class TestParseFrame(unittest.TestCase):
    def test_roundtrip_header_and_iq(self):
        f = rx.parse_frame(make_frame(iq=[(3, 4), (-5, 12)]))
        self.assertIsNotNone(f)
        self.assertEqual(f["node_id"], 1)
        self.assertEqual(f["n_subcarriers"], 2)
        self.assertEqual(f["freq_mhz"], 2412)
        self.assertEqual(f["seq"], 7)
        self.assertEqual(f["rssi"], -42)
        # amplitudes: |(3,4)|=5, |(-5,12)|=13
        self.assertEqual(f["amplitudes"], [5.0, 13.0])

    def test_bad_magic_rejected(self):
        bad = bytearray(make_frame(iq=[(1, 1)]))
        bad[0] ^= 0xFF
        self.assertIsNone(rx.parse_frame(bytes(bad)))

    def test_truncated_rejected(self):
        frame = make_frame(iq=[(1, 2), (3, 4), (5, 6)])
        self.assertIsNone(rx.parse_frame(frame[:22]))

    def test_short_header_rejected(self):
        self.assertIsNone(rx.parse_frame(b"\x01\x00\x11\xc5\x01"))


class TestPresenceHeuristic(unittest.TestCase):
    def test_constant_then_moving(self):
        h = rx.PresenceHeuristic(calibration_secs=10.0)
        # calibration: constant amplitude frames for 10 s -> no event
        for t in range(0, 10):
            self.assertIsNone(h.feed([10.0, 10.0], float(t)))
        # after calibration, big amplitude swing -> present event
        ev = h.feed([30.0, 0.0], 11.0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev["state"], "present")
        # steady again -> absent event once metric drops
        ev2 = None
        for t in range(12, 20):
            ev2 = h.feed([30.0, 0.0], float(t)) or ev2
        # second frame at new constant level: metric 0 -> absent
        self.assertEqual(ev2["state"], "absent")

    def test_no_event_during_calibration(self):
        h = rx.PresenceHeuristic(calibration_secs=60.0)
        for t in range(0, 30):
            self.assertIsNone(h.feed([float(t), 1.0], float(t)))


def make_vitals(
    node_id=1,
    flags=0b101,
    breath_x100=1200,
    hr_x10000=720000,
    rssi=-42,
    persons=1,
    motion=0.5,
    score=0.9,
    ts_ms=123456,
):
    """Vitals packet per upstream spec (32 bytes):
    magic | node u8 | flags u8 | breathing u16 (bpm*100) | HR u32 (bpm*10000)
    | rssi i8 | persons u8 | reserved u16 | motion f32 | score f32
    | timestamp_ms u32 | reserved u32.
    Flags: bit0 presence, bit1 fall, bit2 motion."""
    return struct.pack(
        "<IBBHIbBHffII",
        0xC5110002,
        node_id,
        flags,
        breath_x100,
        hr_x10000,
        rssi,
        persons,
        0,
        motion,
        score,
        ts_ms,
        0,
    )


class TestParseVitalsPacket(unittest.TestCase):
    def test_roundtrip(self):
        v = rx.parse_vitals_packet(make_vitals())
        self.assertIsNotNone(v)
        self.assertEqual(v["node_id"], 1)
        self.assertTrue(v["presence"])
        self.assertFalse(v["fall"])
        self.assertTrue(v["motion"])
        self.assertAlmostEqual(v["breathing_bpm"], 12.0)
        self.assertAlmostEqual(v["heart_rate_bpm"], 72.0)
        self.assertEqual(v["persons"], 1)
        self.assertAlmostEqual(v["presence_score"], 0.9)

    def test_bad_magic_rejected(self):
        bad = bytearray(make_vitals())
        bad[3] ^= 0xFF
        self.assertIsNone(rx.parse_vitals_packet(bytes(bad)))

    def test_truncated_rejected(self):
        self.assertIsNone(rx.parse_vitals_packet(make_vitals()[:31]))


class TestReplayMode(unittest.TestCase):
    def test_replay_empty_rows_returns_no_events(self):
        # An empty JSONL export must replay to zero events, not crash.
        self.assertEqual(rx.replay_events([], calibration_secs=10.0), [])

    def test_replay_malformed_jsonl_exits_2_without_output(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.jsonl"
            p.write_text("not json\n", encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                rc = rx.main(["--replay", str(p), "--calibration-secs", "10"])
            self.assertEqual(rc, 2)
            self.assertIn("error:", err.getvalue())


class TestBatch1Regressions(unittest.TestCase):
    def test_be_magic_rejected(self):
        be = bytearray(make_frame(iq=[(3, 4)]))
        be[:4] = struct.pack(">I", 0xC5110001)
        self.assertIsNone(rx.parse_frame(bytes(be)))

    def test_be_vitals_rejected(self):
        be = bytearray(make_vitals())
        be[:4] = struct.pack(">I", 0xC5110002)
        self.assertIsNone(rx.parse_vitals_packet(bytes(be)))

    def test_feed_empty_amplitudes_no_crash(self):
        h = rx.PresenceHeuristic(calibration_secs=1.0)
        self.assertIsNone(h.feed([], 0.0))

    def test_calibration_needs_min_samples(self):
        h = rx.PresenceHeuristic(calibration_secs=10.0)
        h.feed([10.0, 10.0], 0.0)
        # far future but only 1 comparable metric sample: still calibrating
        self.assertIsNone(h.feed([100.0, 100.0], 1000.0))

    def test_length_change_skips_frame(self):
        h = rx.PresenceHeuristic(calibration_secs=2.0)
        for t in range(0, 3):
            h.feed([10.0, 10.0], float(t))
        # different length: cannot compare -> no spurious absent event
        self.assertIsNone(h.feed([999.0, 999.0, 999.0], 3.0))

    def test_seq_jump_skips_frame(self):
        h = rx.PresenceHeuristic(calibration_secs=2.0)
        for t in range(0, 3):
            h.feed([10.0, 10.0], float(t), seq=t)
        # seq discontinuity (reboot/loss): no determination from this frame
        self.assertIsNone(h.feed([90.0, 90.0], 3.0, seq=500))

    def test_calibration_info_recorded(self):
        h = rx.PresenceHeuristic(calibration_secs=2.0)
        for t in range(0, 9):
            h.feed([10.0, 10.0], float(t))
        info = h.calibration_info
        self.assertIsNotNone(info)
        self.assertGreaterEqual(info["n_samples"], 5)
        self.assertIn("threshold", info)


if __name__ == "__main__":
    unittest.main()
