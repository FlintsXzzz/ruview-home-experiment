"""Tests for scripts/episodes.py — synthetic event streams only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import episodes


class TestEpisodes(unittest.TestCase):
    def test_segments_between_events(self):
        ev = [(0.0, False), (10.0, True), (25.0, False), (40.0, True)]
        eps = episodes.episodes(ev, end_ts=50.0)
        self.assertEqual(
            [(e["state"], e["duration_s"]) for e in eps],
            [("absent", 10.0), ("present", 15.0), ("absent", 15.0), ("present", 10.0)],
        )

    def test_min_duration_filters_flicker(self):
        ev = [(0.0, False), (10.0, True), (11.0, False), (30.0, True)]
        eps = episodes.episodes(ev, end_ts=40.0, min_duration=5.0)
        states = [(e["state"], e["duration_s"]) for e in eps]
        self.assertNotIn(("present", 1.0), states)

    def test_empty_events(self):
        self.assertEqual(episodes.episodes([], end_ts=10.0), [])

    def test_open_ended_terminal_episode(self):
        ev = [(0.0, False), (10.0, True)]
        eps = episodes.episodes(ev, end_ts=None, min_duration=5.0)
        last = eps[-1]
        self.assertTrue(last.get("open_ended"))
        self.assertIsNone(last["duration_s"])
        self.assertEqual(last["state"], "present")


if __name__ == "__main__":
    unittest.main()
