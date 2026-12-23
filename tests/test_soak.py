"""Tests for scripts/soak.py (short synthetic runs only)."""

import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import soak


class SummaryTests(unittest.TestCase):
    def test_summarize(self):
        s = soak.summarize([10.0, 12.5, None, 11.0])
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["first_mb"], 10.0)
        self.assertEqual(s["last_mb"], 11.0)
        self.assertEqual(s["growth_mb"], 1.0)
        self.assertEqual(s["max_mb"], 12.5)
        self.assertEqual(s["min_mb"], 10.0)

    def test_summarize_empty(self):
        self.assertEqual(soak.summarize([])["n"], 0)
        self.assertEqual(soak.summarize([None, None])["growth_mb"], None)


class RssTests(unittest.TestCase):
    def test_rss_of_this_process_is_positive(self):
        val = soak.rss_mb(os.getpid())
        self.assertIsNotNone(val)
        self.assertGreater(val, 0.5)


class RunTests(unittest.TestCase):
    def test_short_command_is_sampled_and_terminated(self):
        buf = io.StringIO()
        summary = soak.run([sys.executable, "-c", "import time; time.sleep(5)"],
                           seconds=1.0, sample_every=0.3, out=buf)
        self.assertGreaterEqual(summary["n"], 1)
        self.assertLess(summary["seconds"], 4.0)
        self.assertTrue(summary["terminated"])
        self.assertIn("growth_mb", summary)
        self.assertIn("exit_code", buf.getvalue())

    def test_fast_command_finishes_on_its_own(self):
        summary = soak.run([sys.executable, "-c", "pass"], seconds=5,
                           sample_every=0.1, out=io.StringIO())
        self.assertEqual(summary["exit_code"], 0)
        self.assertFalse(summary["terminated"])


if __name__ == "__main__":
    unittest.main()
