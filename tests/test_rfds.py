"""Unit tests for RF-DS (synthetic complex-CSI fixtures only)."""

import math
import unittest

from wraith.range_doppler import C
from wraith.rfds import RfdsTracker, apply_fir, gate_weights, mti_fir


class MtiTests(unittest.TestCase):
    def test_zero_dc_and_unity_high_frequency(self):
        taps = mti_fir(63, 0.05)
        self.assertEqual(len(taps), 63)
        self.assertAlmostEqual(sum(taps), 0.0, places=9)
        h_pi = sum(b * ((-1) ** k) for k, b in enumerate(taps))
        self.assertAlmostEqual(abs(h_pi), 1.0, delta=0.05)

    def test_rejects_even_or_bad_cutoff(self):
        with self.assertRaises(ValueError):
            mti_fir(64, 0.05)
        with self.assertRaises(ValueError):
            mti_fir(63, 0.5)

    def test_apply_fir_cancels_constant_series(self):
        taps = mti_fir(31, 0.05)
        out = apply_fir([3 + 4j] * 64, taps)
        self.assertAlmostEqual(max(abs(v) for v in out[30:]), 0.0, places=8)


class GateTests(unittest.TestCase):
    def test_matched_filter_aligns_target_range(self):
        n_sc, bw, target_r = 512, 160e6, 3.0
        df = bw / n_sc
        # Complex channel of a single scatterer at target_r.
        h = [complex(math.cos(-2 * math.pi * n * df * 2 * target_r / C),
                     math.sin(-2 * math.pi * n * df * 2 * target_r / C))
             for n in range(n_sc)]
        on = sum(h[j] * gate_weights(n_sc, target_r, bw)[j]
                 for j in range(n_sc))
        off = sum(h[j] * gate_weights(n_sc, 7.0, bw)[j]
                  for j in range(n_sc))
        self.assertGreater(abs(on), 10.0 * abs(off) + 1.0)


class TrackerTests(unittest.TestCase):
    @staticmethod
    def _frames(n_sc=64, n_t=140, moving=False, amp=10.0, bw=160e6, gate_r=3.0):
        """Static point scatterer at ``gate_r``, then a short burst of 10 Hz
        radial motion (v ~ 0.25 m/s at 6 GHz) at the end.

        The adaptive noise floor spans a long quiet history; sustained motion
        would raise that floor itself, so a walk-in onset is the detectable
        event (matching the paper's transient-oriented SNR window).
        """
        df = bw / n_sc
        out = []
        for t in range(n_t):
            onset = n_t - 10
            active = moving and t >= onset
            phase = (2 * math.pi * 10.0 * (t - onset) / 100.0) if active else 0.0
            out.append([
                complex(amp * math.cos(phase - 2 * math.pi * n * df * 2 * gate_r / C),
                        amp * math.sin(phase - 2 * math.pi * n * df * 2 * gate_r / C))
                for n in range(n_sc)])
        return out

    def test_static_channel_does_not_trigger_presence(self):
        tr = RfdsTracker(160e6, 100.0, ranges_m=(1.0, 3.0, 6.0),
                         n_fft=32, majority=3)
        results = [tr.push(f) for f in self._frames(moving=False)]
        self.assertTrue(results[-1]["ready"])
        self.assertFalse(results[-1]["present"])

    def test_moving_target_triggers_presence_at_its_gate(self):
        tr = RfdsTracker(160e6, 100.0, ranges_m=(1.0, 3.0, 6.0),
                         n_fft=32, majority=3, snr_window=120)
        results = [tr.push(f) for f in self._frames(moving=True)]
        self.assertTrue(results[-1]["ready"])
        self.assertTrue(results[-1]["present"])
        self.assertGreater(results[-1]["snr_db"], 12.0)


if __name__ == "__main__":
    unittest.main()
