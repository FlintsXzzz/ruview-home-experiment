"""Tests for scripts/rssi_compare.py — synthetic replay rows only.

These fixtures are arithmetic proofs that the two arms measure different
features; they are never evidence about a real sensor.
"""

import io
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import rssi_compare as rc

THRESHOLDS = {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9}


def rows_amplitudes_move_rssi_flat(n=12):
    rows = []
    for t in range(n):
        amps = [10.0, 10.0] if t <= 10 else [40.0, 0.0]
        rows.append({"ts": float(t), "node_id": 1, "amplitudes": amps, "rssi": 50})
    return rows


def rows_amplitudes_flat_rssi_moves(n=12):
    rows = []
    for t in range(n):
        rssi = 50 if t <= 10 else 90
        rows.append(
            {"ts": float(t), "node_id": 1, "amplitudes": [10.0, 10.0], "rssi": rssi}
        )
    return rows


class TestArmShape(unittest.TestCase):
    def test_both_arms_produce_identical_output_shape(self):
        rows = rows_amplitudes_move_rssi_flat()
        arms = {
            "csi": rc.csi_events(rows, calibration_secs=10.0),
            "rssi": rc.rssi_events(rows, calibration_secs=10.0),
        }
        for name, events in arms.items():
            self.assertTrue(events, name)
            for ev in events:
                self.assertEqual(set(ev), {"ts", "state", "node_id"}, name)
                self.assertIn(ev["state"], {"present", "absent"}, name)


class TestFeatureSeparation(unittest.TestCase):
    def test_amplitudes_move_but_rssi_flat_arms_disagree(self):
        rows = rows_amplitudes_move_rssi_flat()
        csi = [e["state"] for e in rc.csi_events(rows, calibration_secs=10.0)]
        rssi = [e["state"] for e in rc.rssi_events(rows, calibration_secs=10.0)]
        self.assertIn("present", csi)
        self.assertNotIn("present", rssi)

    def test_rssi_moves_but_amplitudes_flat_arms_disagree(self):
        rows = rows_amplitudes_flat_rssi_moves()
        csi = [e["state"] for e in rc.csi_events(rows, calibration_secs=10.0)]
        rssi = [e["state"] for e in rc.rssi_events(rows, calibration_secs=10.0)]
        self.assertIn("present", rssi)
        self.assertNotIn("present", csi)


class TestCompareCoverage(unittest.TestCase):
    def test_empty_window_before_first_event_is_none(self):
        rows = [
            {"ts": float(100 + t), "node_id": 1, "amplitudes": [10.0, 10.0], "rssi": 50}
            for t in range(12)
        ] + [{"ts": 112.0, "node_id": 1, "amplitudes": [40.0, 0.0], "rssi": 90}]
        res = rc.compare(rows, (0.0, 10.0), [], THRESHOLDS, calibration_secs=10.0)
        self.assertIsNone(res["csi"]["empty_present_pct"])
        self.assertIsNone(res["rssi"]["empty_present_pct"])
        self.assertIsNone(res["delta"]["empty_present_pct"])
        self.assertIn("does not separate", res["verdict"])

    def test_compare_reports_both_arms_and_verdict(self):
        rows = rows_amplitudes_move_rssi_flat()
        trials = [{"enter": 11.0, "exit": 12.0}]
        res = rc.compare(rows, (0.0, 10.0), trials, THRESHOLDS, calibration_secs=10.0)
        self.assertEqual(set(res), {"csi", "rssi", "delta", "verdict"})
        self.assertEqual(
            set(res["delta"]),
            {"empty_present_pct", "hit_rate", "median_latency_s"},
        )
        self.assertIsInstance(res["verdict"], str)

    def test_missing_frames_file_exits_2(self):
        with redirect_stderr(io.StringIO()):
            code = rc.main(
                [
                    "--frames",
                    "/nonexistent/x.jsonl",
                    "--empty",
                    "0,10",
                    "--trials",
                    "/nonexistent/t.json",
                ]
            )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
