"""Tests for scripts/evaluate_g2.py — synthetic event streams only.

These fixtures validate the evaluator arithmetic. They are NOT evidence
about any real sensor.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluate_g2 as g2

EPS = [(0.0, False), (10.0, True), (20.0, False), (30.0, True)]


class TestParseTs(unittest.TestCase):
    def test_epoch_passthrough(self):
        self.assertEqual(g2.parse_ts(42.5), 42.5)

    def test_numeric_string_epoch(self):
        self.assertEqual(g2.parse_ts("1000"), 1000.0)

    def test_iso_zulu(self):
        self.assertEqual(g2.parse_ts("2026-12-14T00:00:00Z"), 1797206400.0)


class TestFractionOn(unittest.TestCase):
    def test_empty_window_all_off(self):
        self.assertEqual(g2.fraction_on([(0.0, False)], 0.0, 100.0), 0.0)

    def test_half_on(self):
        # off 0-50, on 50-100 => 50%
        self.assertAlmostEqual(
            g2.fraction_on([(0.0, False), (50.0, True)], 0.0, 100.0), 50.0
        )

    def test_window_clipping(self):
        # on from t=10; window 20-30 fully on
        self.assertEqual(
            g2.fraction_on(EPS, 20.0, 30.0), 0.0
        )  # off at 20, next on at 30 (instant)
        self.assertEqual(g2.fraction_on(EPS, 11.0, 19.0), 100.0)


class TestDetectionLatency(unittest.TestCase):
    def test_detects_after_enter(self):
        # enter at 25, next on-event at 30 => 5s
        self.assertEqual(g2.detection_latency(EPS, 25.0, 100.0), 5.0)

    def test_already_on_at_enter(self):
        self.assertEqual(g2.detection_latency(EPS, 15.0, 100.0), 0.0)

    def test_missed_trial(self):
        self.assertIsNone(g2.detection_latency([(0.0, False)], 10.0, 100.0))


class TestEvaluate(unittest.TestCase):
    def test_passing_scenario(self):
        events = [(0.0, False), (100.0, True)]  # empty window 0-100 clean
        trials = [{"enter": 200.0, "exit": 300.0}]
        ev = [(0.0, False), (205.0, True), (290.0, False)]
        res = g2.evaluate(
            ev,
            empty_window=(0.0, 100.0),
            trials=trials,
            thresholds={"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9},
        )
        self.assertEqual(res["empty_present_pct"], 0.0)
        self.assertEqual(res["hits"], 1)
        self.assertTrue(res["pass"])

    def test_false_present_fails(self):
        ev = [(0.0, True)]  # always present, even empty room
        res = g2.evaluate(
            ev,
            empty_window=(0.0, 100.0),
            trials=[{"enter": 200.0, "exit": 300.0}],
            thresholds={"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9},
        )
        self.assertFalse(res["pass"])
        self.assertEqual(res["empty_present_pct"], 100.0)


class TestPerturbWindow(unittest.TestCase):
    def test_perturb_present_fraction_reported(self):
        # present (fan running) for half the perturbation window
        ev = [(0.0, False), (100.0, True), (150.0, False)]
        res = g2.evaluate(
            ev,
            empty_window=(0.0, 50.0),
            trials=[{"enter": 200.0, "exit": 300.0}],
            thresholds={"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9},
            perturb_window=(100.0, 200.0),
        )
        self.assertEqual(res["perturb_present_pct"], 50.0)

    def test_no_perturb_window_by_default(self):
        res = g2.evaluate(
            [(0.0, False)],
            empty_window=(0.0, 50.0),
            trials=[],
            thresholds={"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9},
        )
        self.assertIsNone(res["perturb_present_pct"])


class TestCompareVerdict(unittest.TestCase):
    def _res(self, empty_pct, hit_rate):
        return {"empty_present_pct": empty_pct, "hit_rate": hit_rate}

    def test_ruview_dominates(self):
        s = g2.compare_verdict(self._res(5.0, 1.0), self._res(40.0, 0.8))
        self.assertIn("RuView", s)
        self.assertIn("both", s)

    def test_espectre_dominates(self):
        s = g2.compare_verdict(self._res(60.0, 0.7), self._res(2.0, 1.0))
        self.assertIn("ESPectre", s)
        self.assertIn("both", s)

    def test_split_decision_named(self):
        # RuView safer empty-room, ESPectre better detection
        s = g2.compare_verdict(self._res(5.0, 0.7), self._res(30.0, 1.0))
        self.assertIn("split", s)


class TestReplayMode(unittest.TestCase):
    def test_replay_constant_then_motion(self):
        import csi_receiver as rx

        rows = [
            {"ts": float(t), "node_id": 1, "amplitudes": [10.0, 10.0]}
            for t in range(0, 12)
        ] + [{"ts": 12.0, "node_id": 1, "amplitudes": [40.0, 0.0]}]
        events = rx.replay_events(rows, calibration_secs=10.0)
        states = [e["state"] for e in events]
        self.assertIn("present", states)


class TestBatch1Regressions(unittest.TestCase):
    TH = {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9}

    def test_unknown_before_first_event_not_scored_absent(self):
        # first event only at t=500; empty window 0-100 was never observed
        res = g2.evaluate([(500.0, False)], (0.0, 100.0), [], self.TH)
        self.assertIsNone(res["empty_present_pct"])
        self.assertFalse(res["pass"])

    def test_reversed_trial_is_invalid_not_hit(self):
        ev = [(0.0, True)]
        res = g2.evaluate(ev, (0.0, 50.0), [{"enter": 300.0, "exit": 200.0}], self.TH)
        self.assertEqual(res["hits"], 0)
        self.assertTrue(res["trial_results"][0].get("invalid"))
        self.assertFalse(res["pass"])

    def test_load_events_by_node_groups(self):
        import json as _json
        import tempfile
        from pathlib import Path as _P

        with tempfile.TemporaryDirectory() as d:
            p = _P(d) / "ev.jsonl"
            rows = [
                {"ts": 1.0, "state": "present", "node_id": 1},
                {"ts": 2.0, "state": "absent", "node_id": 2},
                {"ts": 3.0, "state": "absent", "node_id": 1},
            ]
            p.write_text("\n".join(_json.dumps(r) for r in rows) + "\n")
            by = g2.load_events_by_node(p)
            self.assertEqual(sorted(by.keys()), [1, 2])
            self.assertEqual(len(by[1]), 2)


class TestBatch2Regressions(unittest.TestCase):
    TH = {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9}

    def test_single_frame_blip_is_not_a_hit(self):
        # present for only 0.5 s inside the trial -> flicker, not a hit
        ev = [(0.0, False), (205.0, True), (205.5, False)]
        res = g2.evaluate(ev, (0.0, 100.0), [{"enter": 200.0, "exit": 300.0}], self.TH)
        self.assertEqual(res["hits"], 0)

    def test_sustained_on_is_a_hit(self):
        ev = [(0.0, False), (205.0, True), (290.0, False)]
        res = g2.evaluate(ev, (0.0, 100.0), [{"enter": 200.0, "exit": 300.0}], self.TH)
        self.assertEqual(res["hits"], 1)
        self.assertIn("median_latency_s", res)

    def test_wilson_ci_reported(self):
        ev = [(0.0, False), (205.0, True), (290.0, False)]
        res = g2.evaluate(ev, (0.0, 100.0), [{"enter": 200.0, "exit": 300.0}], self.TH)
        lo, hi = res["hit_rate_ci95"]
        self.assertLess(lo, 1.0)
        self.assertLessEqual(hi, 1.0)

    def test_stationary_trial_reported_not_gated(self):
        ev = [(0.0, False), (10.0, True), (50.0, False)]
        trials = [
            {"enter": 100.0, "exit": 200.0},
            {"enter": 0.0, "exit": 100.0, "kind": "stationary"},
        ]
        res = g2.evaluate(ev, (0.0, 5.0), trials, self.TH)
        stat = [r for r in res["trial_results"] if r.get("kind") == "stationary"][0]
        self.assertEqual(stat["present_pct"], 40.0)
        self.assertEqual(res["trials_total"], 1)  # stationary excluded from hit rate

    def test_min_duration_filter_drops_flicker(self):
        ev = [(0.0, False), (205.0, True), (205.5, False)]
        res = g2.evaluate(
            ev,
            (0.0, 100.0),
            [{"enter": 200.0, "exit": 300.0}],
            self.TH,
            min_duration_s=2.0,
        )
        self.assertEqual(res["hits"], 0)
        self.assertEqual(res["min_duration_applied"], 2.0)

    def test_cli_bad_empty_window_returns_2(self):
        import contextlib
        import io

        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            rc = g2.main(["--ruview", "x.jsonl", "--empty", "0", "--trials", "t.json"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
