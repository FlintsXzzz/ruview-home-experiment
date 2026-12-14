"""Tests for scripts/evaluate_g3.py — synthetic samples only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluate_g3 as g3


class TestSegmentMae(unittest.TestCase):
    def test_perfect_paced_breathing(self):
        samples = [(float(t), 12.0) for t in range(0, 60, 5)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 0.0, "end": 60.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertEqual(res["segments"][0]["mae"], 0.0)
        self.assertTrue(res["pass"])

    def test_drifting_breathing_fails(self):
        samples = [(float(t), 20.0) for t in range(0, 60, 5)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 0.0, "end": 60.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertEqual(res["segments"][0]["mae"], 8.0)
        self.assertFalse(res["pass"])

    def test_out_of_segment_samples_ignored(self):
        samples = [(0.0, 99.0), (10.0, 12.0), (20.0, 12.0)]
        res = g3.evaluate(
            samples,
            segments=[{"start": 5.0, "end": 25.0, "target_bpm": 12.0}],
            thresholds={"g3_max_mae_bpm": 2.0},
        )
        self.assertEqual(res["segments"][0]["n"], 2)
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
