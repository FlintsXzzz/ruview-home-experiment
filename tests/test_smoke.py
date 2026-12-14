"""Tests for scripts/smoke.py — synthetic end-to-end demo (not evidence)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import smoke


class TestSmoke(unittest.TestCase):
    def test_synthetic_pipeline_passes_all_gates(self):
        res = smoke.run_smoke()
        self.assertTrue(res["g1"]["pass"], res)
        self.assertTrue(res["g2"]["pass"], res)
        self.assertTrue(res["g3"]["pass"], res)
        self.assertGreaterEqual(res["events"], 2)


if __name__ == "__main__":
    unittest.main()
