"""Tests for the CSI presence benchmark (synthetic fixtures only)."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import benchmark_csi_presence as bp


def _rows(kind: str, n: int = 200, fs: float = 20.0, n_sc: int = 16):
    out = []
    for i in range(n):
        t = i / fs
        if kind == "empty":
            amps = [20.0 + 0.01 * math.sin(j + i * 0.01) for j in range(n_sc)]
        else:
            # Walking-like: a few subcarriers swing strongly (frequency-selective).
            amps = [20.0 + (6.0 * math.sin(2 * math.pi * 0.8 * t + j)
                            if j % 4 == 0 else 0.05 * math.sin(j))
                    for j in range(n_sc)]
        out.append({"ts": t, "node_id": 0, "amplitudes": amps})
    return out


class BenchmarkCsiPresenceTests(unittest.TestCase):
    def test_motion_separates_from_empty(self):
        report = bp.evaluate(_rows("empty"), _rows("motion"))
        self.assertEqual(report["tier"], "benchmark")
        self.assertTrue(report["pass"])
        self.assertGreater(report["motion"]["median"], report["empty"]["p95"])
        ratio = report["separation"]["motion_median_over_empty_median"]
        self.assertTrue(ratio is None or ratio > 2.0)

    def test_identical_empty_fails_separation(self):
        report = bp.evaluate(_rows("empty"), _rows("empty"))
        self.assertFalse(report["pass"])

    def test_cli_writes_report(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty.jsonl"
            motion = Path(td) / "motion.jsonl"
            empty.write_text("".join(json.dumps(r) + "\n" for r in _rows("empty")),
                             encoding="utf-8")
            motion.write_text("".join(json.dumps(r) + "\n" for r in _rows("motion")),
                              encoding="utf-8")
            out = Path(td) / "report.json"
            rc = bp.main(["--empty", str(empty), "--motion", str(motion),
                          "--out", str(out)])
            self.assertEqual(rc, 0)
            rep = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(rep["pass"])
            self.assertIn("p95", rep["empty"])


    def test_evaluate_many(self):
        rep = bp.evaluate_many(_rows("empty"), [("motion", _rows("motion")), ("empty2", _rows("empty"))])
        self.assertEqual(len(rep["cases"]), 2)
        self.assertTrue(rep["cases"][0]["pass"])
        self.assertFalse(rep["cases"][1]["pass"])
        self.assertFalse(rep["pass"])  # not all pass

    def test_cli_multi_motion(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "empty.jsonl"
            m1 = Path(td) / "m1.jsonl"
            m2 = Path(td) / "m2.jsonl"
            for p, kind in [(empty, "empty"), (m1, "motion"), (m2, "empty")]:
                p.write_text("".join(json.dumps(r) + "\n" for r in _rows(kind)), encoding="utf-8")
            out = Path(td) / "r.json"
            rc = bp.main(["--empty", str(empty), "--motion", str(m1), "--motion", str(m2),
                          "--label", "walking", "--label", "empty-control", "--out", str(out)])
            self.assertEqual(rc, 1)
            rep = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(rep["cases"][0]["case"], "walking")
            self.assertTrue(rep["cases"][0]["pass"])
            self.assertFalse(rep["cases"][1]["pass"])


if __name__ == "__main__":
    unittest.main()
