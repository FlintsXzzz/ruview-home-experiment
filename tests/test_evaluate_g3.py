"""Tests for scripts/evaluate_g3.py — synthetic samples only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluate_g3 as g3


class TestSegmentMae(unittest.TestCase):
    def test_perfect_paced_breathing(self):
        samples = [(float(t), 12.0) for t in range(0, 61)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 0.0, "end": 60.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertEqual(res["segments"][0]["mae"], 0.0)
        self.assertTrue(res["pass"])

    def test_drifting_breathing_fails(self):
        samples = [(float(t), 20.0) for t in range(0, 61)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 0.0, "end": 60.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertEqual(res["segments"][0]["mae"], 8.0)
        self.assertFalse(res["pass"])

    def test_empty_segments_do_not_pass(self):
        res = g3.evaluate([(0.0, 12.0)], [], {"g3_max_mae_bpm": 2.0})
        self.assertFalse(res["pass"])

    def test_min_samples_enforced(self):
        res = g3.evaluate(
            [(10.0, 12.0)],
            [{"start": 0.0, "end": 100.0, "target_bpm": 12.0}],
            {"g3_max_mae_bpm": 2.0, "g3_min_samples": 3},
        )
        self.assertFalse(res["pass"])

    def test_breathing_bpm_key_accepted(self):
        # load_samples must accept receiver --vitals-out field name
        import json as _json
        import tempfile
        from pathlib import Path as _P

        with tempfile.TemporaryDirectory() as d:
            p = _P(d) / "v.jsonl"
            p.write_text(_json.dumps({"ts": 1.0, "breathing_bpm": 13.5}) + "\n")
            self.assertEqual(g3.load_samples(p), [(1.0, 13.5)])

    def test_out_of_segment_samples_ignored(self):
        samples = [(0.0, 99.0), (10.0, 12.0), (20.0, 12.0), (25.0, 12.0)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 5.0, "end": 25.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0, "g3_min_samples": 3},
        )
        self.assertEqual(res["segments"][0]["n"], 3)
        self.assertTrue(res["pass"])

    def test_empty_segment_fails_not_crashes(self):
        res = g3.evaluate(
            [],
            segments=[{"start": 0.0, "end": 10.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertIsNone(res["segments"][0]["mae"])
        self.assertFalse(res["pass"])


if __name__ == "__main__":
    unittest.main()
