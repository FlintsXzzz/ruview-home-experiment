"""Unit tests for the range-Doppler analysis layer (synthetic fixtures only)."""

import cmath
import math
import unittest

from wraith.range_doppler import (
    C, background_reference, complex_frame, fft, range_doppler, window_scores,
)


def _dft(values):
    n = len(values)
    return [sum(v * cmath.exp(-2j * math.pi * k * i / n)
                for i, v in enumerate(values)) for k in range(n)]


class FftTests(unittest.TestCase):
    def test_matches_direct_dft(self):
        vals = [complex(1 + i, -0.5 * i) for i in range(8)]
        for got, want in zip(fft(vals), _dft(vals)):
            self.assertAlmostEqual(got.real, want.real, places=8)
            self.assertAlmostEqual(got.imag, want.imag, places=8)

    def test_inverse_roundtrip(self):
        vals = [complex(math.sin(i), math.cos(i)) for i in range(16)]
        for got, want in zip(fft(fft(vals), inverse=True), vals):
            self.assertAlmostEqual(got.real, want.real, places=8)
            self.assertAlmostEqual(got.imag, want.imag, places=8)

    def test_rejects_non_power_of_two(self):
        for bad in ([], [1, 2, 3], [1] * 6):
            with self.assertRaises(ValueError):
                fft(bad)

    def test_complex_frame_requires_equal_lengths(self):
        got = complex_frame([3.0, 4.0], [0.0, math.pi / 2])
        self.assertAlmostEqual(got[0].real, 3.0)
        self.assertAlmostEqual(got[1].imag, 4.0)
        with self.assertRaises(ValueError):
            complex_frame([1.0, 2.0], [0.0])


class RangeDopplerTests(unittest.TestCase):
    @staticmethod
    def _scatterer_frames(n_sc=64, n_t=64, range_bin=5, doppler_hz=2.0,
                          fs=100.0, amplitude=10.0):
        """Synthetic moving point scatterer: a delay tone x a phase ramp.

        Positive propagation delay gives a negative phase slope across
        subcarriers (H(f) ~ e^-j2pi f tau), so the inverse FFT peaks at
        ``range_bin``; radial motion adds a phase ramp across time.
        """
        frames = []
        for t in range(n_t):
            phase = 2 * math.pi * doppler_hz * t / fs
            frames.append([
                complex(amplitude * math.cos(phase - 2 * math.pi * range_bin * j / n_sc),
                        amplitude * math.sin(phase - 2 * math.pi * range_bin * j / n_sc))
                for j in range(n_sc)])
        return frames

    def test_range_step_is_physics(self):
        frames = self._scatterer_frames()
        bg = background_reference(frames[:4])
        res = range_doppler(frames, bg, fs=100.0, bandwidth_hz=160e6)
        self.assertAlmostEqual(res["range_step_m"], C / (2 * 160e6), places=4)
        self.assertAlmostEqual(res["doppler_step_hz"], 100.0 / 64, places=4)
        self.assertEqual(len(res["ranges_m"]), 64)
        self.assertEqual(len(res["doppler_hz"]), 64)

    def test_moving_scatterer_peaks_at_expected_range_and_doppler(self):
        frames = self._scatterer_frames(range_bin=5, doppler_hz=5.0)
        # Static background estimated from a quiet (motionless) subset.
        bg = background_reference(self._scatterer_frames(doppler_hz=0.0))
        res = range_doppler(frames, bg, fs=100.0, bandwidth_hz=160e6,
                            range_lo=0.0, range_hi=10.0)
        power = res["power"]
        best_r = max(range(64), key=lambda k: max(power[k]))
        # DC has Hann leakage from the unmodulated static term; check the
        # strongest non-zero Doppler bin instead.
        best_d = max((j for j in range(64) if j != 0),
                     key=lambda j: sum(power[k][j] for k in range(64)))
        self.assertEqual(best_r, 5)
        self.assertAlmostEqual(res["doppler_hz"][best_d], 5.0, delta=1.6)
        self.assertGreater(res["motion_ratio"], 1.0)

    def test_static_channel_is_cancelled_by_background(self):
        frames = self._scatterer_frames(doppler_hz=0.0)
        bg = background_reference(frames)
        res = range_doppler(frames, bg, fs=100.0, bandwidth_hz=160e6,
                            range_lo=0.0, range_hi=10.0)
        self.assertLess(res["motion_power"], 1e-6)

    def test_window_scores_yields_sliding_windows(self):
        frames = self._scatterer_frames()
        bg = background_reference(self._scatterer_frames(doppler_hz=0.0))
        out = list(window_scores(frames, bg, 100.0, 160e6, window=32, hop=16))
        self.assertEqual([s for s, _ in out], [0, 16, 32])
        self.assertTrue(all("motion_ratio" in sc for _, sc in out))
        self.assertTrue(all("power" not in sc for _, sc in out))


if __name__ == "__main__":
    unittest.main()
