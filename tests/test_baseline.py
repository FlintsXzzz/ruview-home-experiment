"""Tests for scripts/baseline.py — synthetic rows and hand-computed math only.

These fixtures prove the arithmetic; they are never evidence about a real
sensor.
"""

import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import baseline as bl

# Amplitude rows chosen so the mean-absolute-delta series is exactly 1, 2, 3.
SERIES_ROWS = [
    {"ts": 0.0, "node_id": 1, "amplitudes": [0.0, 0.0]},
    {"ts": 1.0, "node_id": 1, "amplitudes": [2.0, 0.0]},
    {"ts": 2.0, "node_id": 1, "amplitudes": [2.0, 4.0]},
    {"ts": 3.0, "node_id": 1, "amplitudes": [8.0, 4.0]},
]


class TestComputeBaseline(unittest.TestCase):
    def test_threshold_arithmetic_hand_computed(self):
        # series 1, 2, 3 -> mean 2, std sqrt(2/3), threshold 2 + 3*std
        b = bl.compute_baseline(SERIES_ROWS, (0.0, 10.0), k=3.0, room="lab")
        self.assertEqual(b["room"], "lab")
        self.assertEqual(b["ts"], 10.0)
        self.assertEqual(b["node_count"], 1)
        self.assertEqual(b["n"], 3)
        self.assertEqual(b["k"], 3.0)
        self.assertAlmostEqual(b["metric_mean"], 2.0)
        self.assertAlmostEqual(b["metric_std"], math.sqrt(2 / 3))
        self.assertAlmostEqual(b["threshold"], 2.0 + 3.0 * math.sqrt(2 / 3))

    def test_rows_outside_window_are_ignored(self):
        rows = SERIES_ROWS + [
            {"ts": 100.0, "node_id": 9, "amplitudes": [0.0]},
            {"ts": 101.0, "node_id": 9, "amplitudes": [99.0]},
        ]
        b = bl.compute_baseline(rows, (0.0, 10.0))
        self.assertEqual(b["node_count"], 1)
        self.assertEqual(b["n"], 3)

    def test_empty_window_has_no_statistics(self):
        b = bl.compute_baseline([], (0.0, 10.0))
        self.assertEqual(b["n"], 0)
        self.assertIsNone(b["metric_mean"])
        self.assertIsNone(b["metric_std"])
        self.assertIsNone(b["threshold"])


class TestCompareBaselines(unittest.TestCase):
    def test_exactly_at_limit_is_stable(self):
        res = bl.compare_baselines({"threshold": 100.0}, {"threshold": 125.0}, 25.0)
        self.assertEqual(res["drift_pct"], 25.0)
        self.assertEqual(res["verdict"], "stable")
        self.assertEqual(res["drift_max_pct"], 25.0)

    def test_just_over_limit_is_drifted(self):
        res = bl.compare_baselines({"threshold": 100.0}, {"threshold": 125.01}, 25.0)
        self.assertGreater(res["drift_pct"], 25.0)
        self.assertEqual(res["verdict"], "drifted")

    def test_zero_threshold_is_incomparable(self):
        res = bl.compare_baselines({"threshold": 0.0}, {"threshold": 5.0}, 25.0)
        self.assertIsNone(res["drift_pct"])
        self.assertEqual(res["verdict"], "incomparable")


class TestCli(unittest.TestCase):
    def _write(self, tmp, name, obj):
        path = Path(tmp) / name
        path.write_text(json.dumps(obj), encoding="utf-8")
        return str(path)

    def test_compare_exit_0_when_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._write(tmp, "a.json", {"threshold": 100.0})
            b = self._write(tmp, "b.json", {"threshold": 110.0})
            with redirect_stdout(io.StringIO()):
                code = bl.main(["compare", a, b, "--drift-max-pct", "25"])
        self.assertEqual(code, 0)

    def test_compare_exit_1_when_drifted(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = self._write(tmp, "a.json", {"threshold": 100.0})
            b = self._write(tmp, "b.json", {"threshold": 200.0})
            with redirect_stdout(io.StringIO()):
                code = bl.main(["compare", a, b, "--drift-max-pct", "25"])
        self.assertEqual(code, 1)

    def test_capture_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            frames = Path(tmp) / "frames.jsonl"
            frames.write_text(
                "\n".join(json.dumps(r) for r in SERIES_ROWS) + "\n",
                encoding="utf-8",
            )
            out = Path(tmp) / "base.json"
            with redirect_stdout(io.StringIO()):
                code = bl.main(
                    [
                        "capture",
                        "--frames",
                        str(frames),
                        "--empty",
                        "0,10",
                        "--room",
                        "lab",
                        "--out",
                        str(out),
                    ]
                )
            self.assertEqual(code, 0)
            base = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(base["room"], "lab")
        self.assertEqual(base["n"], 3)

    def test_capture_empty_window_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            frames = Path(tmp) / "frames.jsonl"
            frames.write_text("", encoding="utf-8")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                code = bl.main(
                    [
                        "capture",
                        "--frames",
                        str(frames),
                        "--empty",
                        "0,10",
                        "--room",
                        "lab",
                        "--out",
                        str(Path(tmp) / "base.json"),
                    ]
                )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
