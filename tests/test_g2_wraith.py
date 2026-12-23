"""Tests for scripts/g2_wraith.py (synthetic timelines only)."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import g2_wraith


def _make_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE samples (ts REAL PRIMARY KEY, energy REAL, "
                 "state TEXT, n_links INTEGER, z REAL)")
    conn.executemany("INSERT INTO samples VALUES (?,?,?,?,?)",
                     [(ts, 0.1, st, 3, 0.0) for ts, st in rows])
    conn.commit()
    conn.close()


class SampleLoadingTests(unittest.TestCase):
    def test_db_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "w.db"
            _make_db(db, [(1.0, "EMPTY"), (2.0, "MOTION")])
            self.assertEqual(g2_wraith.samples_from_db(db),
                             [(1.0, "EMPTY"), (2.0, "MOTION")])

    def test_jsonl_roundtrip_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "run.jsonl"
            p.write_text("\n".join([
                json.dumps({"ts": 2.0, "state": "STILL"}),
                json.dumps({"ts": 1.0, "state": "EMPTY"}),
            ]) + "\n", encoding="utf-8")
            self.assertEqual(g2_wraith.samples_from_jsonl(p),
                             [(1.0, "EMPTY"), (2.0, "STILL")])
            p.write_text("not json\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                g2_wraith.samples_from_jsonl(p)


class EventTests(unittest.TestCase):
    def test_still_counts_as_present(self):
        ev = g2_wraith.events_from_samples(
            [(0.0, "EMPTY"), (1.0, "STILL"), (2.0, "MOTION"), (3.0, "ACTIVE"),
             (4.0, "EMPTY")])
        self.assertEqual(ev, [(0.0, False), (1.0, True), (2.0, True),
                              (3.0, True), (4.0, False)])

    def test_exclude_first_drops_calibration(self):
        ev = g2_wraith.events_from_samples(
            [(0.0, "EMPTY"), (5.0, "EMPTY"), (10.0, "MOTION")], exclude_first=6)
        self.assertEqual([ts for ts, _ in ev], [10.0])

    def test_auto_window_clamps_to_known_data(self):
        events = [(100.0, False), (200.0, False)]
        trials = [{"enter": 300.0, "exit": 310.0}]
        self.assertEqual(g2_wraith.auto_empty_window(events, trials, 600),
                         (100.0, 300.0))
        self.assertEqual(g2_wraith.auto_empty_window(events, [], 600), None)


class ScoreTests(unittest.TestCase):
    THRESHOLDS = {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9,
                  "g2_hit_min_on_s": 2.0, "g2_hit_window_s": 10.0}

    def test_clean_run_passes(self):
        # 100 s empty, then a walk-in with sustained presence.
        samples = [(float(t), "EMPTY") for t in range(0, 100)]
        samples += [(float(t), "ACTIVE") for t in range(105, 120)]
        events = g2_wraith.events_from_samples(samples)
        trials = [{"enter": 104.0, "exit": 121.0, "kind": "walk"}]
        rep = g2_wraith.score(events, (0.0, 100.0), trials, self.THRESHOLDS)
        self.assertEqual(rep["empty_present_pct"], 0.0)
        self.assertEqual(rep["hits"], 1)
        self.assertTrue(rep["pass"])
        self.assertEqual(rep["gate"], "G2-wraith")

    def test_false_positives_fail_the_empty_half(self):
        samples = [(float(t), "STILL" if t < 60 else "EMPTY") for t in range(0, 100)]
        events = g2_wraith.events_from_samples(samples)
        rep = g2_wraith.score(events, (0.0, 100.0), [], self.THRESHOLDS)
        self.assertGreater(rep["empty_present_pct"], 20.0)
        self.assertFalse(rep["pass"])

    def test_uncovered_window_is_not_observed_absent(self):
        events = [(50.0, False), (60.0, False)]
        rep = g2_wraith.score(events, (0.0, 40.0), [], self.THRESHOLDS)
        self.assertIsNone(rep["empty_present_pct"])
        self.assertFalse(rep["pass"])

    def test_missed_walk_in_fails(self):
        events = [(float(t), False) for t in range(0, 130)]
        trials = [{"enter": 104.0, "exit": 121.0, "kind": "walk"}]
        rep = g2_wraith.score(events, (0.0, 100.0), trials, self.THRESHOLDS)
        self.assertEqual(rep["hits"], 0)
        self.assertFalse(rep["pass"])


if __name__ == "__main__":
    unittest.main()
