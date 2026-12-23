"""Tests for the 0.2 capture/integration ring.

Covers record/replay, the UDP feed, calibration persistence, the spectral
cadence cue, the doctor, and the new CLI surface.
"""

from __future__ import annotations

import contextlib
import io
import json
import math
import os
import socket
import tempfile
import time
import unittest
from unittest import mock

from wraith.calibration import load_calibration, save_calibration
from wraith.capture import select_backend
from wraith.capture.feed import LinkIngest, UdpFeedBackend
from wraith.capture.record import RecordBackend, ReplayBackend
from wraith.cli import _build_parser
from wraith.dsp import LinkProcessor, dominant_frequency
from wraith.doctor import diagnose
from wraith.engine import SensingEngine


class RecordReplayTests(unittest.TestCase):
    def test_record_then_replay_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "rec.jsonl")
            rec = RecordBackend(select_backend("simulate"), path)
            original = [rec.read() for _ in range(5)]
            rec.close()
            self.assertTrue(os.path.exists(path))

            rb = ReplayBackend(path)
            self.assertTrue(rb.available())
            replayed = [rb.read() for _ in range(5)]
            for orig, rep in zip(original, replayed):
                self.assertEqual(set(orig.links), set(rep.links))
                for bssid in orig.links:
                    self.assertAlmostEqual(orig.links[bssid], rep.links[bssid], places=3)
                self.assertEqual(orig.ssids, rep.ssids)
            self.assertIsNone(rb.read())  # exhausted, no loop

    def test_replay_loops_and_skips_bad_lines(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "rec.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json\n")
                f.write(json.dumps({"ts": 1.0, "links": {"AA": -50.0}}) + "\n")
                f.write(json.dumps({"ts": 1.1, "links": {}}) + "\n")
                f.write(json.dumps({"ts": 1.2, "links": {"AA": -51.0}}) + "\n")
            rb = ReplayBackend(path, loop=True, speed=1000.0)
            self.assertEqual(rb.read().links["AA"], -50.0)
            self.assertEqual(rb.read().links["AA"], -51.0)
            self.assertIsNotNone(rb.read())  # loops back around

    def test_replay_unavailable_for_missing_file(self):
        rb = ReplayBackend(os.path.join(tempfile.gettempdir(),
                                        "wraith-nope-does-not-exist.jsonl"))
        self.assertFalse(rb.available())
        self.assertIsNone(rb.read())


class UdpFeedTests(unittest.TestCase):
    def test_ingest_frames_and_ttl_expiry(self):
        ing = LinkIngest(ttl=5.0)
        self.assertEqual(
            ing.feed({"bssid": "aa:bb", "rssi": -42, "ssid": "x"}, now=100.0), 1)
        self.assertEqual(
            ing.feed({"links": {"CC:DD": -60}, "ssids": {"CC:DD": "y"}},
                     now=100.0), 1)
        self.assertEqual(ing.feed({"bssid": "aa:bb", "rssi": "bad"}, now=100.0), 0)
        self.assertEqual(ing.feed("nonsense", now=100.0), 0)

        s = ing.sample(101.0)
        self.assertEqual(s.links["AA:BB"], -42.0)
        self.assertEqual(s.ssids["CC:DD"], "y")
        self.assertIsNone(ing.sample(106.0))  # everything expired past the TTL

    def test_udp_backend_end_to_end(self):
        backend = UdpFeedBackend(port=0, host="127.0.0.1", ttl=5.0)
        try:
            self.assertTrue(backend.available())
            port = backend.bound_port
            self.assertIsNotNone(port)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.sendto(json.dumps(
                    {"bssid": "11:22:33:44:55:66", "rssi": -55}).encode(),
                    ("127.0.0.1", port))
                sample = None
                for _ in range(100):
                    sample = backend.read()
                    if sample:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(sample)
                self.assertEqual(sample.links["11:22:33:44:55:66"], -55.0)
            finally:
                sock.close()
        finally:
            backend.close()


class CalibrationPersistenceTests(unittest.TestCase):
    def test_save_load_roundtrip_and_corruption(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cal.json")
            self.assertTrue(save_calibration(
                path, {"aa:bb:cc:dd:ee:ff": {"baseline": -52.5, "noise_floor": 1.2}}))
            data = load_calibration(path)
            self.assertIn("AA:BB:CC:DD:EE:FF", data)
            self.assertAlmostEqual(data["AA:BB:CC:DD:EE:FF"]["baseline"], -52.5)

            with open(path, "w", encoding="utf-8") as f:
                f.write("{nope")
            self.assertEqual(load_calibration(path), {})
            self.assertEqual(load_calibration(os.path.join(td, "missing.json")), {})

    def test_link_processor_warm_start(self):
        lp = LinkProcessor("X", baseline=-70.0, noise_floor=2.0)
        self.assertTrue(lp._init)
        self.assertEqual(lp.stats.baseline, -70.0)
        self.assertEqual(lp.noise_floor, 2.0)
        lp.push(-69.0, calibrating=False)
        self.assertLess(abs(lp.stats.baseline - (-70.0)), 1.0)

    def test_engine_saves_and_reloads_calibration(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cal.json")
            sim = select_backend("simulate")
            eng = SensingEngine(sim, calibrate_seconds=0.0, calibration_save=path)
            eng._process(sim.read(), calibrating=True)
            eng._finish_calibration()
            saved = load_calibration(path)
            self.assertEqual(len(saved), 5)

            eng2 = SensingEngine(select_backend("simulate"), calibrate_seconds=0.0,
                                 calibration_load=path)
            eng2._process(eng2.backend.read(), calibrating=False)
            for bssid, proc in eng2.procs.items():
                entry = saved[bssid.upper()]
                self.assertAlmostEqual(proc.noise_floor, entry["noise_floor"])
                self.assertLess(abs(proc.stats.baseline - entry["baseline"]), 1.0)


class SpectralCadenceTests(unittest.TestCase):
    def test_dominant_frequency_finds_tone_and_handles_silence(self):
        fs = 10.0
        vals = [math.sin(2 * math.pi * 1.0 * i / fs) for i in range(64)]
        hz, power = dominant_frequency(vals, fs)
        self.assertAlmostEqual(hz, 1.0, delta=0.1)
        self.assertGreater(power, 0.5)
        self.assertEqual(dominant_frequency([0.0] * 64, fs), (0.0, 0.0))
        self.assertEqual(dominant_frequency([], fs), (0.0, 0.0))


class HeadlessCliTests(unittest.TestCase):
    def test_json_mode_emits_one_object_per_tick(self):
        from wraith.cli import _headless_loop

        ticks = {"n": 0}

        def fake_sleep(_):
            ticks["n"] += 1
            if ticks["n"] >= 2:
                raise KeyboardInterrupt

        eng = mock.Mock()
        eng.get_snapshot.return_value = {
            "ts": 1.0, "state": "MOTION", "energy": 0.5, "z": 1.2,
            "dwell": 2.0, "n_links": 3, "n_reliable": 2, "calibrating": False,
            "calib_remaining": 0.0, "sector": "left", "sector_conf": 0.5,
            "sectors": [0.3, 0.1, 0.1]}
        buf = io.StringIO()
        with mock.patch("wraith.cli.time.sleep", side_effect=fake_sleep), \
                contextlib.redirect_stdout(buf):
            rc = _headless_loop(eng, as_json=True)
        self.assertEqual(rc, 0)
        lines = [l for l in buf.getvalue().splitlines() if l.startswith("{")]
        self.assertEqual(len(lines), 2)
        first = json.loads(lines[0])
        self.assertEqual(first["state"], "MOTION")
        self.assertNotIn("backend", first)  # compact schema


class DoctorAndCliTests(unittest.TestCase):
    def test_doctor_core_checks(self):
        checks = diagnose(probe_network=False)
        names = [c[0] for c in checks]
        self.assertIn("python", names)
        self.assertIn("dashboard", names)
        dashboard = next(c for c in checks if c[0] == "dashboard")
        self.assertEqual(dashboard[1], "ok")

    def test_macos_backend_is_unavailable_off_darwin(self):
        from unittest import mock
        from wraith.capture.macos import MacOSBackend
        with mock.patch("wraith.capture.macos.sys.platform", "win32"):
            self.assertFalse(MacOSBackend().available())

    def test_cli_parser_accepts_new_flags(self):
        args = _build_parser().parse_args([
            "--replay", "x.jsonl", "--replay-loop", "--replay-speed", "4",
            "--udp-port", "9999", "--webhook", "http://localhost/hook",
            "--json", "--save-calibration", "cal.json",
            "--csi-nexmon", "x.pcap", "--nexmon-chip", "4339",
        ])
        self.assertEqual(args.udp_port, 9999)
        self.assertTrue(args.replay_loop)
        self.assertEqual(args.replay_speed, 4.0)
        self.assertEqual(args.webhook, ["http://localhost/hook"])
        self.assertTrue(args.json)
        self.assertEqual(args.save_calibration, "cal.json")
        self.assertEqual(args.csi_nexmon, "x.pcap")
        self.assertEqual(args.nexmon_chip, "4339")


if __name__ == "__main__":
    unittest.main()
