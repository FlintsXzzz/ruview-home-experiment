"""Tests for scripts/evidence_log.py — synthetic fixtures only."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evidence_log as el


def entry(**over):
    base = {
        "ts": "2026-12-14T00:00:00Z",
        "step": "g2",
        "proof_stage": "system",
        "board": "ESP32-S3-DevKitC-1",
        "firmware": "v0.8.8-esp32",
        "server_digest": "sha256:abc",
        "action": "empty-room window",
        "observed": "present 12% of window",
        "expected": "present <20%",
        "verdict": "pass",
        "artifact": "evidence/system/g2.log",
    }
    base.update(over)
    return base


class TestValidateEntry(unittest.TestCase):
    def test_valid_entry_has_no_errors(self):
        self.assertEqual(el.validate_entry(entry()), [])

    def test_missing_field_is_error(self):
        e = entry()
        del e["observed"]
        self.assertTrue(any("observed" in err for err in el.validate_entry(e)))

    def test_bad_proof_stage_is_error(self):
        errs = el.validate_entry(entry(proof_stage="vibes"))
        self.assertTrue(any("proof_stage" in err for err in errs))

    def test_bad_verdict_is_error(self):
        errs = el.validate_entry(entry(verdict="great"))
        self.assertTrue(any("verdict" in err for err in errs))

    def test_embedded_secret_is_error(self):
        errs = el.validate_entry(entry(action="started with password=hunter2"))
        self.assertTrue(any("secret" in err.lower() for err in errs))


class TestAppendAndLoad(unittest.TestCase):
    def test_append_then_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.jsonl"
            el.append_entry(p, entry())
            el.append_entry(p, entry(step="g3", verdict="unverified"))
            rows = el.load_log(p)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1]["step"], "g3")

    def test_append_invalid_entry_raises(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.jsonl"
            with self.assertRaises(ValueError):
                el.append_entry(p, entry(proof_stage="nope"))

    def test_load_log_reports_bad_line_number(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.jsonl"
            p.write_text(json.dumps(entry()) + "\nnot json\n")
            with self.assertRaises(ValueError) as cm:
                el.load_log(p)
            self.assertIn("line 2", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
