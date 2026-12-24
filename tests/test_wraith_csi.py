"""Tests for the genuine-CSI analytics layer and its sources."""

from __future__ import annotations

import json
import math
import os
import socket
import tempfile
import time
import unittest

from wraith.capture import select_backend
from wraith.csi import (
    BREATHING_BAND,
    CsiAnalyzer,
    DemoCsiSource,
    FileCsiSource,
    UdpCsiSource,
    band_power,
    breathing_estimate,
    conjugate_ratio,
    doppler_profile,
    fresnel_modulation,
    frequency_grid,
    hampel_series,
    parse_row,
    power_spectrum,
    range_resolution_m,
    sanitize_phase,
    unwrap_phase,
    variance_ratio_select,
)
from wraith.engine import SensingEngine


class RowParsingTests(unittest.TestCase):
    def test_parse_row_validates_and_never_invents(self):
        r = parse_row({"ts": 1.0, "amplitudes": [1, 2, 3],
                       "phases": [0.1, 0.2], "rssi": "-50"})
        self.assertEqual(r["amplitudes"], [1.0, 2.0, 3.0])
        self.assertIsNone(r["phases"])          # wrong length -> dropped
        self.assertEqual(r["rssi"], -50.0)
        self.assertIsNone(parse_row({"amplitudes": [1]}))   # too short
        self.assertIsNone(parse_row({"amplitudes": "nope"}))
        self.assertIsNone(parse_row("not a row"))


class PhaseTests(unittest.TestCase):
    def test_unwrap_removes_two_pi_jumps(self):
        raw = [0.0, 3.0, 0.1, 3.2]              # wrapped sequence
        un = unwrap_phase(raw)
        for a, b in zip(un, un[1:]):
            self.assertLess(abs(b - a), math.pi)

    def test_sanitize_removes_linear_slope_and_offset(self):
        # A pure ramp (SFO-like) plus a constant (CFO-like) should vanish.
        phases = [0.7 + 0.2 * i for i in range(16)]
        for v in sanitize_phase(phases):
            self.assertAlmostEqual(v, 0.0, places=6)

    def test_conjugate_ratio_cancels_common_phase(self):
        amps1, amps2 = [2.0, 4.0], [1.0, 1.0]
        ph1, ph2 = [0.5, -0.3], [0.5, -0.3]
        amps, phases = conjugate_ratio(amps1, ph1, amps2, ph2)
        self.assertEqual(amps, [2.0, 4.0])
        for p in phases:
            self.assertAlmostEqual(p, 0.0)


class FeatureTests(unittest.TestCase):
    def test_hampel_rejects_spike(self):
        vals = [1.0, 1.1, 0.9, 1.0, 1.05, 100.0, 1.0]
        self.assertLess(max(hampel_series(vals)), 10)

    def test_variance_ratio_picks_the_sensitive_subcarrier(self):
        # Subcarrier 0 is static; subcarrier 1 swings only in the motion half.
        matrix = [[1.0, 1.0] for _ in range(10)]
        matrix += [[1.0, 5.0] if i % 2 else [1.0, -5.0] for i in range(10)]
        self.assertEqual(variance_ratio_select(matrix, k=1), [1])

    def test_goertzel_finds_a_tone(self):
        fs = 20.0
        series = [math.sin(2 * math.pi * 0.25 * i / fs) for i in range(320)]
        freqs = frequency_grid(fs, 0.1, 0.6, 0.01)
        spec = power_spectrum(series, fs, freqs)
        self.assertAlmostEqual(freqs[spec.index(max(spec))], 0.25, delta=0.03)

    def test_breathing_estimate_reads_15_bpm(self):
        fs = 20.0
        series = [math.sin(2 * math.pi * 0.25 * i / fs) for i in range(400)]
        bpm, conf = breathing_estimate(series, fs)
        self.assertAlmostEqual(bpm, 15.0, delta=2.0)
        self.assertGreater(conf, 0.1)

    def test_breathing_needs_enough_samples(self):
        self.assertEqual(breathing_estimate([1.0, 2.0], 20.0), (0.0, 0.0))

    def test_detrend_removes_ramp(self):
        from wraith.csi import detrend_linear
        for v in detrend_linear([1.0 + 0.5 * i for i in range(10)]):
            self.assertAlmostEqual(v, 0.0, places=6)

    def test_breathing_survives_slow_drift(self):
        fs = 20.0
        series = [math.sin(2 * math.pi * 0.25 * i / fs) + 0.02 * i
                  for i in range(400)]
        bpm, _conf = breathing_estimate(series, fs)
        self.assertAlmostEqual(bpm, 15.0, delta=2.0)

    def test_doppler_profile_peaks_with_fast_motion(self):
        fs = 20.0
        matrix = [[math.sin(2 * math.pi * 1.0 * i / fs) for _ in range(4)]
                  for i in range(80)]
        freqs, powers = doppler_profile(matrix, fs)
        self.assertTrue(freqs and powers)
        self.assertAlmostEqual(freqs[powers.index(max(powers))], 1.0, delta=0.2)

    def test_band_power_isolates_the_band(self):
        freqs = [0.1, 0.25, 1.0]
        spec = [1.0, 5.0, 2.0]
        self.assertEqual(band_power(spec, freqs, *BREATHING_BAND), 6.0)

    def test_fresnel_and_range_resolution_are_honest_physics(self):
        self.assertAlmostEqual(fresnel_modulation(0.0), 0.0)
        # Full swing at a quarter of the path change: 2d = λ/4 -> d = λ/8.
        self.assertGreater(fresnel_modulation(0.125 / 8.0), 0.99)
        self.assertAlmostEqual(fresnel_modulation(0.125 / 4.0), 0.0, places=6)
        self.assertAlmostEqual(range_resolution_m(20e6), 7.49, delta=0.05)
        self.assertEqual(range_resolution_m(0), float("inf"))


class AnalyzerTests(unittest.TestCase):
    @staticmethod
    def _feed(analyzer, source, n):
        for _ in range(n):
            row = source.read_one()
            if row is None:
                break
            analyzer.push(row)

    def test_demo_csi_is_analysed_and_labelled_synthetic(self):
        an = CsiAnalyzer(window=128)
        self._feed(an, DemoCsiSource(seed=1), 200)
        snap = an.snapshot()
        self.assertTrue(snap.active)
        self.assertTrue(snap.synthetic)
        self.assertEqual(snap.subcarriers, 56)
        self.assertGreater(snap.fs, 5.0)
        self.assertTrue(snap.selected)
        self.assertTrue(snap.spectrum)
        self.assertGreaterEqual(snap.rows, 200)
        self.assertLess(snap.motion, 1.0)   # normalized, not a raw variance

    def test_no_rows_means_inactive(self):
        an = CsiAnalyzer()
        self.assertFalse(an.snapshot().active)
        self.assertFalse(an.push({"bad": "row"}).active)

    def test_high_rate_breathing_uses_a_duration_window(self):
        # At 62.5 Hz the old 256-sample default was only 4 s - below the 8 s
        # breathing minimum - so breathing could never lock on real CSI.
        an = CsiAnalyzer()  # default capacity
        fs = 62.5
        for i in range(800):
            t = i / fs
            breath = math.sin(2 * math.pi * 0.25 * t)
            an.push({"ts": t,
                     "amplitudes": [20 + 2 * breath + 0.1 * math.sin(j)
                                    for j in range(24)]})
        snap = an.snapshot()
        self.assertAlmostEqual(snap.breathing_bpm, 15.0, delta=3.0)
        self.assertGreater(snap.breathing_conf, 0.0)

    def test_two_antenna_conjugate_pair_cancels_cfo(self):
        # Two chains in the same frame carry a large shared CFO ramp; only
        # the inter-antenna phase difference changes (at the halfway point).
        # The conjugate product must cancel the CFO and track that change.
        an = CsiAnalyzer()
        fs, n_sc, frames = 10.0, 8, 40
        for i in range(frames):
            t = i / fs
            cfo = 20.0 * t
            env = 0.8 * math.sin(2 * math.pi * 0.5 * t)
            for chain, offset in ((0, 0.0), (1, env)):
                ph = [((cfo + 0.2 * j + offset + math.pi)
                       % (2 * math.pi)) - math.pi for j in range(n_sc)]
                an.push({"ts": t, "node_id": chain,
                         "amplitudes": [20.0 + 0.1 * j for j in range(n_sc)],
                         "phases": ph})
        snap = an.snapshot()
        self.assertGreater(snap.conj_pairs, 0)
        self.assertGreater(snap.conj_phase_rms, 0.05)
        self.assertLess(snap.conj_phase_rms, 0.12)
        # Single-chain temporal phase motion would have been dominated by CFO.
        self.assertGreater(20.0 / fs / math.pi, snap.conj_phase_rms * 4.0)
        self.assertEqual(snap.to_dict()["conj_pairs"], snap.conj_pairs)

    def test_single_chain_leaves_conjugate_diagnostic_zero(self):
        an = CsiAnalyzer()
        for i in range(40):
            an.push({"ts": i / 10.0, "node_id": 0,
                     "amplitudes": [20.0, 21.0, 19.5],
                     "phases": [0.1 * i, 0.2 * i, -0.1 * i]})
        snap = an.snapshot()
        self.assertEqual(snap.conj_pairs, 0)
        self.assertEqual(snap.conj_phase_rms, 0.0)

    def test_unpaired_chains_do_not_enter_conjugate_product(self):
        an = CsiAnalyzer()
        for i in range(10):
            an.push({"ts": i / 10.0, "node_id": 0,
                     "amplitudes": [20.0, 21.0], "phases": [0.1, 0.2]})
            # Different timestamp and different subcarrier count -> no pair.
            an.push({"ts": i / 10.0 + 1.0, "node_id": 1,
                     "amplitudes": [20.0, 21.0, 22.0],
                     "phases": [0.1, 0.2, 0.3]})
        self.assertEqual(an.snapshot().conj_pairs, 0)

    def test_engine_snapshot_carries_csi(self):
        eng = SensingEngine(select_backend("simulate"), calibrate_seconds=0.0,
                            csi_source=DemoCsiSource(seed=2))
        try:
            for _ in range(10):
                eng._poll_csi()
            eng._process(eng.backend.read(), calibrating=False)
            snap = eng.get_snapshot()
            self.assertTrue(snap["csi"]["active"])
            self.assertTrue(snap["csi"]["synthetic"])
        finally:
            eng.stop()

    def test_engine_without_csi_source_reports_empty(self):
        eng = SensingEngine(select_backend("simulate"), calibrate_seconds=0.0)
        try:
            eng._process(eng.backend.read(), calibrating=False)
            self.assertEqual(eng.get_snapshot()["csi"], {})
        finally:
            eng.stop()


class SourceTests(unittest.TestCase):
    def test_file_source_reads_jsonl_and_skips_junk(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "csi.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write("not json\n")
                f.write(json.dumps({"ts": 1.0, "amplitudes": [1, 2]}) + "\n")
                f.write(json.dumps({"ts": 2.0, "amplitudes": [3, 4]}) + "\n")
            src = FileCsiSource(path)
            try:
                self.assertEqual(src.read_one()["ts"], 1.0)
                self.assertEqual(src.read_one()["ts"], 2.0)
                self.assertIsNone(src.read_one())
            finally:
                src.close()

    def test_file_source_follow_joins_at_eof(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "csi.jsonl")
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"ts": 1.0, "amplitudes": [1, 2]}) + "\n")
            src = FileCsiSource(path, follow=True)
            try:
                self.assertIsNone(src.read_one())    # joins at end
                with open(path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"ts": 2.0, "amplitudes": [3, 4]}) + "\n")
                self.assertEqual(src.read_one()["ts"], 2.0)
            finally:
                src.close()

    def test_udp_source_end_to_end(self):
        src = UdpCsiSource(port=0, host="127.0.0.1")
        try:
            self.assertTrue(src.available())
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.sendto(
                    json.dumps({"ts": 5.0, "amplitudes": [1, 2, 3]}).encode(),
                    ("127.0.0.1", src.bound_port))
                row = None
                for _ in range(100):
                    row = src.read_one()
                    if row:
                        break
                    time.sleep(0.01)
                self.assertIsNotNone(row)
                self.assertEqual(row["ts"], 5.0)
            finally:
                sock.close()
        finally:
            src.close()


if __name__ == "__main__":
    unittest.main()
