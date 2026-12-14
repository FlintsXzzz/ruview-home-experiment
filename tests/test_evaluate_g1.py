"""Tests for scripts/evaluate_g1.py — synthetic receiver stats only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evaluate_g1 as g1

TH = {"g1_min_hz": 15}


class TestParseStats(unittest.TestCase):
    def test_extracts_fps_values(self):
        text = "stats: 19.8 fps, frames=198 bad=0 other=3\nnoise line\nstats: 20.1 fps, frames=399 bad=1 other=5\n"
        self.assertEqual(g1.parse_stats(text), [19.8, 20.1])

    def test_no_stats_lines(self):
        self.assertEqual(g1.parse_stats("nothing here\n"), [])


class TestEvaluateG1(unittest.TestCase):
    def test_sustained_pass(self):
        res = g1.evaluate([19.5, 20.0, 18.8, 20.2, 19.9, 20.0], TH, min_windows=6)
        self.assertTrue(res["pass"])
        self.assertEqual(res["min_fps"], 18.8)
        self.assertEqual(res["n_windows"], 6)

    def test_single_dip_fails(self):
        res = g1.evaluate([20.0, 20.0, 3.1, 20.0, 20.0, 20.0], TH, min_windows=6)
        self.assertFalse(res["pass"])
        self.assertEqual(res["min_fps"], 3.1)

    def test_too_few_windows_fails(self):
        res = g1.evaluate([20.0, 20.0], TH, min_windows=6)
        self.assertFalse(res["pass"])

    def test_empty_fails_not_crashes(self):
        res = g1.evaluate([], TH, min_windows=6)
        self.assertIsNone(res["min_fps"])
        self.assertFalse(res["pass"])


class TestParseStatsJsonl(unittest.TestCase):
    def test_jsonl_stats_lines(self):
        text = (
            '{"ts": 1000.0, "fps": 19.9, "frames": 199}\n'
            '{"ts": 1010.0, "fps": 20.1, "frames": 400}\n'
        )
        self.assertEqual(g1.parse_stats(text), [19.9, 20.1])

    def test_mixed_text_and_jsonl(self):
        text = (
            "stats: 18.0 fps, frames=180 bad=0 other=0\n"
            '{"ts": 1010.0, "fps": 20.1, "frames": 400}\n'
        )
        self.assertEqual(g1.parse_stats(text), [18.0, 20.1])

    def test_bad_fps_values_skipped(self):
        text = (
            '{"ts": 1.0, "fps": "fast"}\n'
            '{"ts": 2.0, "fps": null}\n'
            "stats: 19.0 fps, frames=190 bad=0 other=0\n"
        )
        self.assertEqual(g1.parse_stats(text), [19.0])

    def test_gap_in_timestamps_fails(self):
        th = {"g1_min_hz": 15}
        stamps = [1000.0 + 10 * i for i in range(30)] + [
            2000.0 + 10 * i for i in range(30)
        ]
        res = g1.evaluate([20.0] * 60, th, min_windows=60, timestamps=stamps)
        self.assertFalse(res["pass"])

    def test_cli_missing_log_returns_2(self):
        import contextlib
        import io

        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            rc = g1.main(["--log", "/nonexistent/stats.log"])
        self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
