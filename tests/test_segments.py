"""Tests for scripts/segments.py — synthetic fixtures only.

These are arithmetic proofs about segment planning and validation,
never evidence about a real sensor or breathing session.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import segments

THRESHOLDS = {"g3_min_samples": 60}


def _quiet_main(argv):
    """Run the CLI with stdout/stderr captured, returning its exit code."""
    with (
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        return segments.main(argv)


class TestPlanSegments(unittest.TestCase):
    def test_contiguous_non_overlapping(self):
        segs = segments.plan_segments([12.0, 18.0], 180, 1000.0)
        self.assertEqual(len(segs), 2)
        self.assertEqual(segs[0]["start"], 1000.0)
        self.assertEqual(segs[0]["end"], 1180.0)
        self.assertEqual(segs[1]["start"], segs[0]["end"])
        self.assertEqual(segs[1]["end"], 1360.0)
        self.assertEqual([s["target_bpm"] for s in segs], [12.0, 18.0])

    def test_deterministic_for_same_start(self):
        self.assertEqual(
            segments.plan_segments([12.0, 18.0], 180, 1000.0),
            segments.plan_segments([12.0, 18.0], 180, 1000.0),
        )

    def test_anchor_shifts_plan(self):
        a = segments.plan_segments([12.0], 60, 0.0)
        b = segments.plan_segments([12.0], 60, 100.0)
        self.assertEqual(b[0]["start"] - a[0]["start"], 100.0)


class TestValidateSegments(unittest.TestCase):
    def test_accepts_valid_plan(self):
        ok, problems = segments.validate_segments(
            segments.plan_segments([12.0, 18.0], 180, 1000.0), THRESHOLDS
        )
        self.assertTrue(ok)
        self.assertEqual(problems, [])

    def test_rejects_overlap(self):
        ok, problems = segments.validate_segments(
            [
                {"start": 0.0, "end": 100.0, "target_bpm": 12.0},
                {"start": 50.0, "end": 150.0, "target_bpm": 18.0},
            ],
            THRESHOLDS,
        )
        self.assertFalse(ok)
        self.assertTrue(any("overlap" in p for p in problems))

    def test_rejects_short_segment(self):
        ok, problems = segments.validate_segments(
            [
                {"start": 0.0, "end": 30.0, "target_bpm": 12.0},
                {"start": 30.0, "end": 60.0, "target_bpm": 18.0},
            ],
            THRESHOLDS,
        )
        self.assertFalse(ok)
        self.assertTrue(any("shorter" in p for p in problems))

    def test_rejects_single_segment(self):
        ok, problems = segments.validate_segments(
            [{"start": 0.0, "end": 180.0, "target_bpm": 12.0}], THRESHOLDS
        )
        self.assertFalse(ok)
        self.assertTrue(any("at least 2" in p for p in problems))

    def test_rejects_duplicate_targets(self):
        ok, problems = segments.validate_segments(
            segments.plan_segments([12.0, 12.0], 180, 0.0), THRESHOLDS
        )
        self.assertFalse(ok)
        self.assertTrue(any("duplicate" in p for p in problems))

    def test_rejects_non_positive_bpm(self):
        ok, problems = segments.validate_segments(
            segments.plan_segments([0.0, 18.0], 180, 0.0), THRESHOLDS
        )
        self.assertFalse(ok)
        self.assertTrue(any("target_bpm" in p for p in problems))

    def test_rejects_non_finite(self):
        ok, problems = segments.validate_segments(
            [
                {"start": 0.0, "end": 180.0, "target_bpm": 12.0},
                {"start": 180.0, "end": float("nan"), "target_bpm": 18.0},
            ],
            THRESHOLDS,
        )
        self.assertFalse(ok)
        self.assertTrue(any("non-finite" in p for p in problems))


class TestCli(unittest.TestCase):
    def test_out_then_validate_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "segments.json"
            rc = _quiet_main(
                [
                    "--targets",
                    "12,18",
                    "--secs",
                    "180",
                    "--start",
                    "1797206400",
                    "--out",
                    str(out),
                ]
            )
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 2)
            self.assertEqual(_quiet_main(["--validate", str(out)]), 0)

    def test_validate_garbage_returns_2(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text("not json", encoding="utf-8")
            self.assertEqual(_quiet_main(["--validate", str(bad)]), 2)

    def test_cues_with_explicit_epoch(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = segments.main(["--cues", "--start", "1797206400"])
        self.assertEqual(rc, 0)
        text = buf.getvalue()
        self.assertIn("breathe 12/min for 3m 0s", text)
        self.assertIn("breathe 18/min for 3m 0s", text)
        self.assertIn("press enter-free", text)


if __name__ == "__main__":
    unittest.main()
