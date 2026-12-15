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

    def test_secret_shapes_are_error(self):
        # Fixtures are assembled from fragments so the source file never
        # contains a token-shaped literal (secret scanners flag those).
        shapes = {
            "openai_key": "sk-" + "proj-" + "abcdefghijklmnop",
            "github_classic": "ghp_" + "abcdefghijklmnopqrst",
            "github_fine_grained": "github" + "_pat_" + "abcdefghijklmnopqrst",
            "aws_key": "AKIA" + "ABCDEFGHIJKLMNOP",
            "aws_session": "ASIA" + "ABCDEFGHIJKLMNOP",
            "slack": "xoxb-" + "1234567890-abcdefgh",
            "jwt": "eyJ" + "header" + "." + "payload" + "." + "signature",
            "pem": "-----BEGIN " + "RSA PRIVATE KEY-----",
            "url_userinfo": "https" + "://user" + ":hunter2@" + "example.com",
            "token_assignment": "token" + ": abc123",
            "api_key_assignment": "api_key" + "=abc123",
            "authorization_assignment": "authorization" + ": Basic abc123",
        }
        for name, value in shapes.items():
            with self.subTest(shape=name):
                errs = el.validate_entry(entry(observed=value))
                self.assertTrue(any("secret" in err.lower() for err in errs), name)

    def test_benign_text_is_not_secret(self):
        benign = [
            "token bucket rate limiter",
            "rotation of secrets scheduled",
            "sk-learn classifier",
            "eyJ is not a jwt",
            "-----BEGIN CERTIFICATE-----",
            "https://example.com/path@v1",
            "see https://github.com/FlintsXzzz for details",
        ]
        for value in benign:
            with self.subTest(text=value):
                self.assertEqual(el.validate_entry(entry(observed=value)), [])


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

    def test_validate_does_not_enforce_ts_order(self):
        """Documented gap: the log has no integrity mechanism.

        load_log preserves file order and validate_entry only checks the
        schema / verdict / proof_stage / secret rules, so an out-of-order or
        hand-edited entry still validates. Pinned so adding an integrity
        check becomes a deliberate, visible change.
        """
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.jsonl"
            el.append_entry(p, entry(ts="2026-12-15T00:00:00Z"))
            el.append_entry(p, entry(ts="2026-12-14T00:00:00Z", verdict="fail"))
            rows = el.load_log(p)
            self.assertEqual(
                [r["ts"] for r in rows],
                ["2026-12-15T00:00:00Z", "2026-12-14T00:00:00Z"],
            )
            self.assertEqual([e for r in rows for e in el.validate_entry(r)], [])

    def test_load_log_reports_bad_line_number(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.jsonl"
            p.write_text(json.dumps(entry()) + "\nnot json\n")
            with self.assertRaises(ValueError) as cm:
                el.load_log(p)
            self.assertIn("line 2", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
