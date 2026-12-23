"""Tests for scripts/evaluate_pose.py (synthetic poses only)."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluate_pose as ep


def _rot_z(deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def _apply(points, scale, R, t):
    return [[scale * sum(R[i][j] * p[j] for j in range(3)) + t[i]
             for i in range(3)] for p in points]


class PoseMetricTests(unittest.TestCase):
    BASE = [[0.0, 0.0, 0.0], [0.2, 0.1, 0.0], [0.1, 0.3, 0.05],
            [-0.2, 0.15, -0.1], [0.05, -0.2, 0.2]]

    def test_identical_is_zero(self):
        self.assertAlmostEqual(ep.mpjpe(self.BASE, self.BASE), 0.0)
        self.assertAlmostEqual(ep.pa_mpjpe(self.BASE, self.BASE), 0.0, places=6)

    def test_pa_recovers_a_similarity_transform(self):
        R, t, s = _rot_z(37), [1.0, -2.0, 0.5], 2.5
        moved = _apply(self.BASE, s, R, t)
        self.assertGreater(ep.mpjpe(moved, self.BASE), 0.1)
        self.assertLess(ep.pa_mpjpe(moved, self.BASE), 1e-6)

        scale, Rh, th = ep.similarity_fit(moved, self.BASE)
        self.assertAlmostEqual(scale, 1.0 / s, places=6)  # inverse mapping
        self.assertLess(ep.mpjpe(_apply(moved, scale, Rh, th), self.BASE), 1e-6)

    def test_pa_is_scale_invariant(self):
        scaled = [[3.0 * x for x in p] for p in self.BASE]
        self.assertLess(ep.pa_mpjpe(scaled, self.BASE), 1e-6)
        self.assertGreater(ep.mpjpe(scaled, self.BASE), 0.1)

    def test_root_alignment_removes_pure_translation(self):
        shifted = [[p[0] + 5.0, p[1] - 3.0, p[2] + 2.0] for p in self.BASE]
        self.assertAlmostEqual(
            ep.mpjpe(ep.root_align(shifted), ep.root_align(self.BASE)), 0.0)
        self.assertGreater(ep.mpjpe(shifted, self.BASE), 1.0)

    def test_evaluate_reports_and_matches_frames(self):
        moved = [[p[0] + 1.0, p[1], p[2]] for p in self.BASE]
        pred = {"0": self.BASE, "1": self.BASE, "2": self.BASE}
        gt = {"0": self.BASE, "1": moved, "2": self.BASE}
        rep = ep.evaluate(pred, gt)
        self.assertEqual(rep["frames"], 3)
        self.assertEqual(rep["joints"], 5)
        self.assertGreater(rep["mpjpe_raw"], 0.0)
        self.assertLess(rep["pa_mpjpe"], 1e-6)
        self.assertEqual(len(rep["per_joint_pa"]), 5)

    def test_mismatched_joint_counts_raise(self):
        with self.assertRaises(ValueError):
            ep.evaluate({"0": self.BASE}, {"0": self.BASE[:3]})

    def test_no_common_frames_raise(self):
        with self.assertRaises(ValueError):
            ep.evaluate({"a": self.BASE}, {"b": self.BASE})

    def test_load_validates_rows(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.jsonl"
            p.write_text(json.dumps({"frame": 0, "keypoints": [[1, 2, 3]]})
                         + "\nbad\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ep.load(p)

    def test_cli_writes_report(self):
        with tempfile.TemporaryDirectory() as td:
            pred = Path(td) / "p.jsonl"
            gt = Path(td) / "g.jsonl"
            out = Path(td) / "o.json"
            pred.write_text("".join(
                json.dumps({"frame": 0, "keypoints": [list(p)]}) + "\n"
                for p in self.BASE), encoding="utf-8")
            gt.write_text("".join(
                json.dumps({"frame": 0, "keypoints": [list(p)]}) + "\n"
                for p in self.BASE), encoding="utf-8")
            self.assertEqual(ep.main(["--pred", str(pred), "--gt", str(gt),
                                      "--out", str(out)]), 0)
            rep = json.loads(out.read_text(encoding="utf-8"))
            self.assertAlmostEqual(rep["pa_mpjpe"], 0.0, places=6)


if __name__ == "__main__":
    unittest.main()
