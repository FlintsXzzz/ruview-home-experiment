"""Tests for scripts/marker.py — ground-truth trial marking."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import marker


class TestMarker(unittest.TestCase):
    def test_enter_exit_pairing(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "trials.json"
            marker.append_marker(p, "enter", ts=100.0)
            marker.append_marker(p, "enter", ts=200.0)  # orphan enter ignored later
            marker.append_marker(p, "exit", ts=260.0)
            trials = marker.load_trials(p)
            self.assertEqual(len(trials), 1)
            self.assertEqual(trials[0]["enter"], 200.0)
            self.assertEqual(trials[0]["exit"], 260.0)

    def test_stationary_kind(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "trials.json"
            marker.append_marker(p, "enter", ts=10.0, kind="stationary")
            marker.append_marker(p, "exit", ts=310.0)
            trials = marker.load_trials(p)
            self.assertEqual(trials[0]["kind"], "stationary")

    def test_sha256_of_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "trials.json"
            marker.append_marker(p, "enter", ts=1.0)
            h1 = marker.file_sha256(p)
            marker.append_marker(p, "exit", ts=2.0)
            self.assertNotEqual(h1, marker.file_sha256(p))
            self.assertEqual(len(h1), 64)


if __name__ == "__main__":
    unittest.main()
