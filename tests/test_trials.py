"""Tests for scripts/trials.py - synthetic fixtures only.

These windows prove the generator/validator arithmetic; they are NOT
evidence about any real sensor. All start epochs are explicit (no clock).
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import trials


class TestGenerate(unittest.TestCase):
    def test_walk10_ten_complete_non_overlapping_pairs(self):
        generated = trials.generate("walk10", 1000.0)
        self.assertEqual(len(generated), 10)
        for trial in generated:
            self.assertEqual(trial["kind"], "walk")
            self.assertIn("enter", trial)
            self.assertIn("exit", trial)
            self.assertGreater(trial["exit"], trial["enter"])
        spans = sorted((t["enter"], t["exit"]) for t in generated)
        for (_, prev_end), (next_start, _) in zip(spans, spans[1:]):
            self.assertGreaterEqual(next_start, prev_end)

    def test_stationary_single_300s_trial(self):
        generated = trials.generate("stationary", 500.0)
        self.assertEqual(len(generated), 1)
        self.assertEqual(generated[0]["kind"], "stationary")
        self.assertEqual(generated[0]["exit"] - generated[0]["enter"], 300.0)

    def test_unknown_protocol_raises(self):
        with self.assertRaises(ValueError):
            trials.generate("bogus", 0.0)


class TestCheck(unittest.TestCase):
    def test_accepts_generated_walk10(self):
        ok, errors = trials.check(trials.generate("walk10", 0.0), "walk10")
        self.assertTrue(ok)
        self.assertEqual(errors, [])

    def test_rejects_truncated_pair(self):
        generated = trials.generate("walk10", 0.0)
        generated[0] = {"enter": generated[0]["enter"], "kind": "walk"}
        ok, errors = trials.check(generated, "walk10")
        self.assertFalse(ok)
        self.assertTrue(any("incomplete" in e for e in errors))

    def test_rejects_overlap(self):
        generated = trials.generate("walk10", 0.0)
        generated[1]["enter"] = generated[0]["exit"] - 5.0
        ok, errors = trials.check(generated, "walk10")
        self.assertFalse(ok)
        self.assertTrue(any("overlaps" in e for e in errors))

    def test_rejects_wrong_count(self):
        ok, errors = trials.check(trials.generate("walk10", 0.0)[:-1], "walk10")
        self.assertFalse(ok)
        self.assertTrue(any("expected 10" in e for e in errors))

    def test_rejects_non_positive_duration(self):
        bad = [{"enter": 10.0, "exit": 10.0, "kind": "walk"}] * 10
        ok, errors = trials.check(bad, "walk10")
        self.assertFalse(ok)
        self.assertTrue(any("must be after" in e for e in errors))

    def test_non_list_input(self):
        ok, errors = trials.check({"not": "a list"}, "walk10")
        self.assertFalse(ok)
        self.assertTrue(errors)


class TestPerturbWindows(unittest.TestCase):
    def test_separate_non_overlapping_300s(self):
        windows = trials.perturb_windows(1000.0)
        self.assertEqual([w["label"] for w in windows], ["fan", "microwave"])
        for window in windows:
            self.assertEqual(window["end"] - window["start"], 300.0)
        self.assertGreaterEqual(windows[1]["start"], windows[0]["end"])


class TestCli(unittest.TestCase):
    def test_trials_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "trials.json"
            rc = trials.main(
                ["--out", str(out), "--protocol", "walk10", "--start", "1000"]
            )
            self.assertEqual(rc, 0)
            loaded = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(trials.check(loaded, "walk10")[0])
            self.assertEqual(
                trials.main(["--check", str(out), "--protocol", "walk10"]), 0
            )

    def test_check_mode_exits_2_on_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            bad = Path(d) / "bad.json"
            bad.write_text(json.dumps([{"enter": 1.0}]), encoding="utf-8")
            self.assertEqual(
                trials.main(["--check", str(bad), "--protocol", "walk10"]), 2
            )

    def test_perturb_mode_writes_separate_file_and_prints_argv(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "perturb.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = trials.main(["--perturb-out", str(out), "--start", "1000"])
            self.assertEqual(rc, 0)
            windows = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(windows), 2)
            self.assertIn("--perturb 1000,1300", buf.getvalue())
            self.assertNotIn("--perturb 1300,1600", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
