"""End-to-end integration test on recorded CSI JSONL (synthetic fixture).

Wires the receiver replay path (csi_receiver) -> gate evaluators
(evaluate_g1 / evaluate_g2) -> evidence log (evidence_log). The recorded
fixture is written to a tempdir at runtime, so nothing is committed and
nothing is written into the repo. Hermetic: no hardware, no network.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import csi_receiver
import evaluate_g1
import evaluate_g2
import evidence_log

THRESHOLDS = {
    "g1_min_hz": 15,
    "g2_empty_max_present_pct": 20.0,
    "g2_min_hit_rate": 0.9,
}


def _recorded_rows():
    """12 s calm (t=0..11) then 9 s of motion (t=12..20), one node."""
    rows = [{"ts": float(t), "node_id": 1, "amplitudes": [10.0] * 4} for t in range(12)]
    rows += [
        {
            "ts": float(t),
            "node_id": 1,
            "amplitudes": [40.0, 0.0, 40.0, 0.0]
            if t % 2 == 0
            else [0.0, 40.0, 0.0, 40.0],
        }
        for t in range(12, 21)
    ]
    return rows


class TestRecordedPipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # Fixture is synthesized at runtime; no data files are committed.
        self.csi_path = self.tmp / "recorded-csi.jsonl"
        self.csi_path.write_text(
            "\n".join(json.dumps(r) for r in _recorded_rows()) + "\n",
            encoding="utf-8",
        )

    def test_receiver_to_gates_to_evidence(self):
        # --- receiver replay path: recorded amplitudes -> presence events
        rows = [
            json.loads(line)
            for line in self.csi_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        events = csi_receiver.replay_events(rows, calibration_secs=10.0)
        # Hand-computed: calibration finalizes at t=10 -> first event
        # "absent" at t=10; motion at t=12 flips the state to "present".
        self.assertEqual(
            [(e["ts"], e["state"]) for e in events],
            [(10.0, "absent"), (12.0, "present")],
        )
        ev_tuples = [(e["ts"], e["state"] == "present") for e in events]

        # --- G2: empty window 10-12 s has 0% present; walk-in 12-20 s is a hit
        g2 = evaluate_g2.evaluate(
            ev_tuples,
            empty_window=(10.0, 12.0),
            trials=[{"enter": 12.0, "exit": 20.0}],
            thresholds=THRESHOLDS,
        )
        self.assertEqual(g2["empty_present_pct"], 0.0)
        self.assertEqual(g2["hit_rate"], 1.0)
        self.assertTrue(g2["pass"], g2)

        # --- G1: 60 stats windows at 20 fps (>=15) pass the gate
        stats_text = "".join(
            json.dumps({"ts": 1000.0 + 10 * i, "fps": 20.0, "frames": 200}) + "\n"
            for i in range(60)
        )
        stats_path = self.tmp / "stats.jsonl"
        stats_path.write_text(stats_text, encoding="utf-8")
        records = evaluate_g1.parse_stats_records(
            stats_path.read_text(encoding="utf-8")
        )
        g1 = evaluate_g1.evaluate(
            [r["fps"] for r in records],
            THRESHOLDS,
            min_windows=60,
            timestamps=[r["ts"] for r in records],
        )
        self.assertEqual(g1["n_windows"], 60)
        self.assertEqual(g1["min_fps"], 20.0)
        self.assertTrue(g1["pass"], g1)

        # --- evidence log: append the verdict, read it back
        log_path = self.tmp / "experiment-log.jsonl"
        evidence_log.append_entry(
            log_path,
            {
                "ts": "2026-12-15T00:00:00Z",
                "step": "g2",
                "proof_stage": "host",
                "board": None,
                "firmware": None,
                "server_digest": None,
                "action": "recorded-data integration (synthetic)",
                "observed": (
                    f"empty {g2['empty_present_pct']}% / hit {g2['hit_rate']}"
                ),
                "expected": "empty <=20% / hit >=0.9",
                "verdict": "pass" if (g1["pass"] and g2["pass"]) else "fail",
                "artifact": None,
            },
        )
        logged = evidence_log.load_log(log_path)
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]["step"], "g2")
        self.assertEqual(logged[0]["verdict"], "pass")

    def test_evidence_log_rejects_planted_secret(self):
        log_path = self.tmp / "experiment-log.jsonl"
        planted = {
            "ts": "2026-12-15T00:00:00Z",
            "step": "g2",
            "proof_stage": "host",
            "board": None,
            "firmware": None,
            "server_digest": None,
            "action": "connect with api_token=deadbeefcafef00d",
            "observed": "x",
            "expected": "y",
            "verdict": "pass",
            "artifact": None,
        }
        errs = evidence_log.validate_entry(planted)
        self.assertTrue(any("secret" in e.lower() for e in errs), errs)
        with self.assertRaises(ValueError):
            evidence_log.append_entry(log_path, planted)
        self.assertFalse(log_path.exists())


if __name__ == "__main__":
    unittest.main()
