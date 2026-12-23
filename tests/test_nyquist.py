"""Tests for scripts/nyquist.py (pure arithmetic, synthetic only)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import nyquist


class TestBands(unittest.TestCase):
    def test_nyquist_is_half_the_rate(self):
        self.assertEqual(nyquist.max_observable_hz(10.0), 5.0)
        self.assertEqual(nyquist.max_observable_hz(0.0), 0.0)
        self.assertEqual(nyquist.max_observable_hz(-3.0), 0.0)

    def test_low_rate_cannot_support_either_band(self):
        rep = nyquist.check(1.0)  # Nyquist 0.5 Hz
        self.assertFalse(rep["breathing"])
        self.assertFalse(rep["heart_rate"])

    def test_moderate_rate_supports_breathing_only(self):
        rep = nyquist.check(2.5)  # Nyquist 1.25 Hz
        self.assertTrue(rep["breathing"])
        self.assertFalse(rep["heart_rate"])  # 2 Hz band needs fs >= ~4.4

    def test_high_rate_supports_both(self):
        rep = nyquist.check(20.0)
        self.assertTrue(rep["breathing"])
        self.assertTrue(rep["heart_rate"])

    def test_safety_margin_is_applied(self):
        # Exactly at Nyquist for the top of the heart band: 4 Hz -> Nyquist 2 Hz
        self.assertFalse(nyquist.band_supported(nyquist.HEART_BAND_HZ, 4.0))
        self.assertTrue(nyquist.band_supported(nyquist.HEART_BAND_HZ, 4.45))


class TestEstimateFs(unittest.TestCase):
    def test_regular_timestamps(self):
        self.assertAlmostEqual(nyquist.estimate_fs([0, 0.5, 1.0, 1.5]), 2.0)

    def test_unsorted_and_duplicates(self):
        self.assertAlmostEqual(nyquist.estimate_fs([1.0, 0.0, 0.5, 0.5, 1.5]), 2.0)

    def test_unusable_input(self):
        self.assertEqual(nyquist.estimate_fs([]), 0.0)
        self.assertEqual(nyquist.estimate_fs([5.0, 5.0]), 0.0)

    def test_jsonl_key_extraction(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "frames.jsonl"
            rows = [{"ts": i * 0.05, "amplitudes": [1, 2]} for i in range(10)]
            rows.append({"no_ts": True})
            rows.append("not a dict")
            path.write_text("\n".join(
                r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n",
                encoding="utf-8")
            fs = nyquist.estimate_fs(nyquist.timestamps_from_jsonl(path))
            self.assertAlmostEqual(fs, 20.0)


if __name__ == "__main__":
    unittest.main()
