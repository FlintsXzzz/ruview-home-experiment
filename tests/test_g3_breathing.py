"""Tests for the G3 paced-breathing scorer (synthetic fixtures only)."""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import g3_breathing as g3


def _fixture(path: Path, bpm: float, n_sc: int = 90, fs: float = 25.0,
             seconds: float = 60.0, amp_only: bool = False):
    """Synthetic amplitude-modulated CSI with a paced breathing tone."""
    n = int(seconds * fs)
    with open(path, "w", encoding="utf-8", newline="") as f:
        for i in range(n):
            t = i / fs
            tone = 2.0 * math.sin(2.0 * math.pi * bpm / 60.0 * t)
            amps = [20.0 + tone * (1.0 if j == 0 else 0.02)
                    + 0.01 * math.sin(j + i * 0.1) for j in range(n_sc)]
            if amp_only:
                f.write(",".join(f"{v:.4f}" for v in amps) + "\n")
            else:
                phases = [0.1 * math.sin(j) for _ in [0] for j in range(n_sc)]
                f.write(",".join(f"{v:.4f}" for v in [t] + amps + phases) + "\n")


class G3Tests(unittest.TestCase):
    def test_truth_from_name(self):
        self.assertEqual(g3.truth_from_name(Path("s10_15BPM.csv")), 15)
        self.assertEqual(g3.truth_from_name(Path("s12_21.csv")), 21)
        self.assertIsNone(g3.truth_from_name(Path("notes.csv")))

    def test_amp_phase_csv_recovers_fs_and_paced_rate(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s1_15BPM.csv"
            _fixture(p, 15.0)
            fs, rows = g3.load_csv(p)
            self.assertAlmostEqual(fs, 25.0, delta=0.1)
            self.assertEqual(len(rows[0][1]), 90)
            report = g3.evaluate([p], window_s=20.0)
            self.assertEqual(report["tier"], "benchmark")
            self.assertGreater(report["windows"], 0)
            self.assertLess(report["mae_bpm"], 2.0)
            self.assertAlmostEqual(
                report["by_truth_bpm"]["15"]["median_est_bpm"], 15.0, delta=2.0)

    def test_amp_only_csv_requires_fs(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s1_12BPM.csv"
            _fixture(p, 12.0, amp_only=True)
            with self.assertRaises(ValueError):
                g3.load_csv(p)
            fs, rows = g3.load_csv(p, fs_hint=25.0)
            self.assertAlmostEqual(fs, 25.0)
            self.assertEqual(len(rows), 1500)

    def test_cli_passes_and_writes_report(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            gates = d / "gates.json"
            gates.write_text(json.dumps({"g3_max_mae_bpm": 2.0,
                                         "g3_min_samples": 6}),
                             encoding="utf-8")
            for bpm in (9, 15, 21):
                _fixture(d / f"s1_{bpm}BPM.csv", float(bpm), seconds=60.0)
            out = d / "g3.json"
            rc = g3.main(["--data", str(d), "--pattern", "s1_*BPM.csv",
                          "--out", str(out), "--config", str(gates)])
            self.assertEqual(rc, 0)
            rep = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(rep["pass"])
            self.assertEqual(rep["files"], 3)

    def test_cli_fails_when_mae_exceeds_gate(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            gates = d / "gates.json"
            gates.write_text(json.dumps({"g3_max_mae_bpm": 2.0,
                                         "g3_min_samples": 6}),
                             encoding="utf-8")
            for bpm in (9, 15, 21):
                _fixture(d / f"s1_{bpm}BPM.csv", 30.0, seconds=60.0)
            rc = g3.main(["--data", str(d), "--pattern", "s1_*BPM.csv",
                          "--config", str(gates)])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
