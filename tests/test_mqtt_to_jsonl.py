"""Tests for scripts/mqtt_to_jsonl.py conversion logic (no broker needed)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import mqtt_to_jsonl as m


class TestPayloadToState(unittest.TestCase):
    def test_home_assistant_on_off(self):
        self.assertEqual(m.payload_to_state("ON"), "present")
        self.assertEqual(m.payload_to_state("off"), "absent")

    def test_motion_clear_words(self):
        self.assertEqual(m.payload_to_state("motion"), "present")
        self.assertEqual(m.payload_to_state("clear"), "absent")

    def test_json_payloads(self):
        self.assertEqual(m.payload_to_state('{"state": "occupied"}'), "present")
        self.assertEqual(m.payload_to_state('{"presence": false}'), "absent")
        self.assertEqual(m.payload_to_state('{"value": 1}'), "present")

    def test_unknown_returns_none(self):
        self.assertIsNone(m.payload_to_state("banana"))
        self.assertIsNone(m.payload_to_state(""))


class TestStateTracker(unittest.TestCase):
    def test_emits_only_on_change_per_topic(self):
        t = m.StateTracker()
        self.assertIsNotNone(t.feed("esp/node1/motion", "ON", 100.0))
        self.assertIsNone(t.feed("esp/node1/motion", "ON", 101.0))  # dup suppressed
        ev = t.feed("esp/node1/motion", "OFF", 102.0)
        self.assertEqual(ev["state"], "absent")
        self.assertEqual(ev["node_id"], "esp/node1/motion")

    def test_unknown_payload_no_event(self):
        t = m.StateTracker()
        self.assertIsNone(t.feed("x/y", "garbage", 1.0))

    def test_json_first_key_unknown_falls_through(self):
        self.assertEqual(
            m.payload_to_state('{"state": "unknown", "value": 1}'), "present"
        )
        self.assertEqual(
            m.payload_to_state('{"state": null, "presence": true}'), "present"
        )


if __name__ == "__main__":
    unittest.main()
