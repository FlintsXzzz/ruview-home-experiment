"""Tests for scripts/fuse.py - synthetic fixtures only.

These rows prove the fusion arithmetic; they are NOT evidence about any
real sensor. Node ids are arbitrary integers, timestamps explicit epochs.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import fuse

THRESHOLDS = {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9}


class TestLoadEventsByNode(unittest.TestCase):
    def test_groups_defaults_and_counts_malformed(self):
        rows = [
            {"ts": 1.0, "state": "present", "node_id": 1},
            {"ts": 2.0, "state": "absent"},  # no node_id -> node 0
            {"ts": "bad", "state": "present", "node_id": 1},  # malformed ts
            {"ts": 3.0, "state": "weird", "node_id": 1},  # unknown state
            [1, 2],  # not an object
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "events.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            by_node = fuse.load_events_by_node(path)
        self.assertEqual(sorted(by_node), [0, 1])
        self.assertEqual(by_node[0], [(2.0, "absent")])
        self.assertEqual(by_node[1], [(1.0, "present")])
        self.assertEqual(by_node.skipped, 3)


class TestFuse(unittest.TestCase):
    # Only node 1 sees the walk; node 2 is silent/absent throughout.
    PER_NODE = {
        1: [(0.0, "absent"), (10.0, "present"), (20.0, "absent")],
        2: [(0.0, "absent")],
    }

    def test_any_vs_n_of_m_asymmetry(self):
        any_fused = dict(fuse.fuse(self.PER_NODE, "any"))
        self.assertEqual(any_fused[10.0], "present")
        self.assertEqual(any_fused[20.0], "absent")

        nofm = dict(fuse.fuse(self.PER_NODE, "n-of-m", min_nodes=2))
        self.assertEqual(nofm[10.0], "absent")  # only 1 of 2 nodes present
        self.assertEqual(nofm[0.0], "absent")

    def test_majority_tie_resolves_absent(self):
        per_node = {1: [(0.0, "present")], 2: [(0.0, "absent")]}
        fused = dict(fuse.fuse(per_node, "majority"))
        self.assertEqual(fused[0.0], "absent")  # 1 of 2 is not > half

    def test_majority_with_third_node(self):
        per_node = {
            1: [(0.0, "present")],
            2: [(0.0, "absent")],
            3: [(5.0, "present")],
        }
        fused = dict(fuse.fuse(per_node, "majority"))
        self.assertEqual(fused[0.0], "absent")
        self.assertEqual(fused[5.0], "present")  # 2 of 3

    def test_silent_node_does_not_vote(self):
        per_node = {1: [(0.0, "present")], 2: [(50.0, "absent")]}
        majority = dict(fuse.fuse(per_node, "majority"))
        self.assertEqual(majority[0.0], "present")  # 1 of 1 votes
        nofm = dict(fuse.fuse(per_node, "n-of-m", min_nodes=2))
        self.assertEqual(nofm[0.0], "absent")  # node 2 has not spoken yet
        self.assertEqual(nofm[50.0], "absent")

    def test_unknown_policy_raises(self):
        with self.assertRaises(ValueError):
            fuse.fuse({1: [(0.0, "present")]}, "bogus")

    def test_empty_input(self):
        self.assertEqual(fuse.fuse({}, "any"), [])


class TestToRows(unittest.TestCase):
    def test_evaluator_shaped_and_monotonic(self):
        per_node = {
            1: [(2.0, "present"), (4.0, "absent")],
            2: [(1.0, "present"), (3.0, "present")],
        }
        fused = fuse.fuse(per_node, "any")
        rows = fuse.to_rows(fused)
        self.assertEqual([r["ts"] for r in rows], [1.0, 2.0, 3.0, 4.0])
        for row in rows:
            self.assertEqual(set(row), {"ts", "state", "node_id"})
            self.assertEqual(row["node_id"], 0)
            self.assertIn(row["state"], {"present", "absent"})
        self.assertEqual([r["ts"] for r in rows], sorted(r["ts"] for r in rows))


class TestCompareSources(unittest.TestCase):
    def test_one_entry_per_node_plus_fused(self):
        per_node = {
            1: [(0.0, "absent"), (10.0, "present"), (20.0, "absent")],
            2: [(0.0, "absent"), (15.0, "present"), (25.0, "absent")],
        }
        result = fuse.compare_sources(
            per_node, (0.0, 30.0), [], THRESHOLDS, policy="any", min_nodes=2
        )
        self.assertEqual(set(result), {"node_1", "node_2", "fused", "winner"})
        self.assertIn("hit_rate", result["fused"])
        self.assertIsInstance(result["winner"], str)

    def test_empty_per_node(self):
        result = fuse.compare_sources({}, (0.0, 10.0), [], THRESHOLDS)
        self.assertEqual(set(result), {"fused", "winner"})


if __name__ == "__main__":
    unittest.main()
