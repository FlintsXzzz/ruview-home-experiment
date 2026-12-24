"""Range-Filtered Doppler Spectrum (RF-DS) on genuine complex CSI.

Independent, pure-Python implementation of the RF-DS idea described by
Sanson, Shah & Frascolla, *Human Presence Detection via Wi-Fi Range-Filtered
Doppler Spectrum on Commodity Laptops*, PerCom 2026 WiSense (Best Paper),
arXiv:2603.10845, DOI:10.1109/percomworkshops68308.2026.11585301.

Why this exists
---------------
Monostatic COTS laptop CSI is dominated by Tx/Rx self-interference and static
multipath. A full 2-D range-Doppler FFT is expensive and its zero-Doppler
cancellation (subtracting the temporal mean) has poor frequency selectivity.
RF-DS instead:

1. Applies a **matched filter in the frequency domain** at a small set of
   range gates (only ~9 gates, not all 512 delay bins).
2. Applies an **MTI high-pass FIR** with a cosine window per gate to suppress
   zero/slow Doppler clutter while keeping small motions (breathing).
3. Computes a Doppler spectrum per gate and an **adaptive clipped noise floor**
   over recent windows, giving an SNR in dB per gate.
4. Uses a **detection time window** and **majority vote** for a stable
   presence decision.

Status: `[heuristic]` / research replication. The default parameters follow
the paper's Table I, but **no accuracy claim is made here** - evaluate on your
own data (see `scripts/rfds.py`). Never fed synthetic CSI or RSSI.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Deque, Dict, List, Sequence

from .range_doppler import C, fft


def _sinc(x: float) -> float:
    return 1.0 if abs(x) < 1e-12 else math.sin(math.pi * x) / (math.pi * x)


def mti_fir(n_taps: int = 64, cutoff: float = 0.05) -> List[float]:
    """Cosine-windowed high-pass MTI FIR with exact zero DC gain.

    ``cutoff`` is normalized Doppler in cycles per frame (0..0.5); smaller
    values reject only very slow/zero Doppler and preserve breathing.
    """
    if n_taps < 3 or n_taps % 2 == 0:
        raise ValueError("n_taps must be odd and >= 3")
    if not (0.0 < cutoff < 0.5):
        raise ValueError("cutoff must be in (0, 0.5)")
    center = (n_taps - 1) / 2.0
    low = []
    for k in range(n_taps):
        w = 0.5 - 0.5 * math.cos(2.0 * math.pi * k / (n_taps - 1))
        low.append(2.0 * cutoff * _sinc(2.0 * cutoff * (k - center)) * w)
    total = sum(low) or 1.0
    low = [v / total for v in low]
    high = [-v for v in low]
    high[int(center)] += 1.0
    return high


def gate_weights(n_sc: int, range_m: float, bandwidth_hz: float,
                 taper: bool = True) -> List[complex]:
    """Frequency-domain matched filter for one range gate.

    ``H(f) ~ exp(-j 2 pi f * 2R/c)`` for a scatterer at range ``R``, so
    multiplying by ``exp(+j 2 pi n df * 2R/c)`` cancels its phase and makes
    that gate add coherently (phase-compensated matched filter).
    """
    if n_sc < 2 or bandwidth_hz <= 0 or range_m < 0:
        raise ValueError("invalid gate parameters")
    df = bandwidth_hz / n_sc
    out = []
    for n in range(n_sc):
        w = (0.5 - 0.5 * math.cos(2.0 * math.pi * n / (n_sc - 1))
             if taper else 1.0)
        phi = 2.0 * math.pi * n * df * (2.0 * range_m / C)
        out.append(complex(w * math.cos(phi), w * math.sin(phi)))
    return out


def apply_fir(series: Sequence[complex], taps: Sequence[float]) -> List[complex]:
    """Causal FIR filter, zero-padded before the first sample."""
    n = len(taps)
    out = []
    for i in range(len(series)):
        acc = 0j
        for k in range(min(n, i + 1)):
            acc += series[i - k] * taps[k]
        out.append(acc)
    return out


class RfdsTracker:
    """Streaming RF-DS presence estimator over genuine complex CSI frames."""

    def __init__(self, bandwidth_hz: float, fs: float,
                 ranges_m: Sequence[float] = (0.7, 1.6, 2.6, 3.5, 4.4, 5.3,
                                              6.2, 7.1, 8.0),
                 n_fft: int = 32, n_taps: int = 63, cutoff: float = 0.005,
                 snr_window: int = 1920, threshold_db: float = 12.0,
                 majority: int = 3, det_window: int = 3):
        if fs <= 0 or bandwidth_hz <= 0 or n_fft < 4:
            raise ValueError("fs, bandwidth must be positive and n_fft >= 4")
        self.bandwidth_hz = bandwidth_hz
        self.fs = fs
        self.ranges_m = list(ranges_m)
        self.n_fft = n_fft
        self.taps = mti_fir(n_taps, cutoff)
        self.snr_window = max(2, int(snr_window))
        self.threshold_db = float(threshold_db)
        self.majority = max(1, int(majority))
        self.det_window = max(1, int(det_window))
        self._weights: Dict[int, List[complex]] = {}
        self._raw: List[Deque[complex]] = [deque(maxlen=len(self.taps))
                                           for _ in self.ranges_m]
        self._filtered: List[Deque[complex]] = [deque(maxlen=self.n_fft)
                                                 for _ in self.ranges_m]
        self._spectra: List[Deque[List[float]]] = [deque(maxlen=self.det_window)
                                                   for _ in self.ranges_m]
        self._peaks: List[Deque[float]] = [deque(maxlen=self.snr_window)
                                           for _ in self.ranges_m]
        self._votes: Deque[bool] = deque(maxlen=self.majority)
        self.frames = 0

    def _gate_values(self, frame: Sequence[complex], n_sc: int) -> List[complex]:
        weights = self._weights.get(n_sc)
        if weights is None:
            weights = [gate_weights(n_sc, r, self.bandwidth_hz)
                       for r in self.ranges_m]
            self._weights[n_sc] = weights
        return [sum(frame[j] * w[j] for j in range(n_sc)) for w in weights]

    def push(self, frame: Sequence[complex]) -> dict:
        """Ingest one complex subcarrier vector; returns an RF-DS decision."""
        n_sc = len(frame)
        if n_sc < 2:
            return {"ready": False, "present": None}
        vals = self._gate_values(frame, n_sc)
        for i, v in enumerate(vals):
            raw = self._raw[i]
            raw.appendleft(v)
            # Streaming MTI FIR: exact zero-DC high-pass per range gate.
            self._filtered[i].append(
                sum(raw[k] * self.taps[k] for k in range(len(raw))))
        self.frames += 1
        # Discard the FIR startup transient before collecting baseline peaks.
        warmup = max(self.n_fft, len(self.taps) + self.n_fft)
        if self.frames < warmup:
            return {"ready": False, "present": None}
        # Doppler FFT on the last n_fft filtered samples of each gate.
        snrs: List[float] = []
        peak_freq: List[float] = []
        for i in range(len(self.ranges_m)):
            spec = fft(self._filtered[i])
            powers = [abs(v) ** 2 for v in spec]
            self._spectra[i].append(powers)
            # Detection-window averaging in the spectrum domain (paper's
            # W_det) stabilizes the estimate before SNR thresholding.
            if len(self._spectra[i]) > 1:
                powers = [sum(s[j] for s in self._spectra[i]) / len(self._spectra[i])
                          for j in range(len(powers))]
            best = max(range(len(powers)), key=lambda j: powers[j])
            peak = powers[best]
            peak_freq.append((best if best < len(powers) // 2
                              else best - len(powers)) * self.fs / len(powers))
            hist = self._peaks[i]
            hist.append(peak)
            # Clipped noise floor: transients cannot inflate the baseline.
            mu = sum(hist) / len(hist)
            floor = sum(min(p, mu + 3.0 * mu) for p in hist) / len(hist) + 1e-12
            snrs.append(10.0 * math.log10(peak / floor))
        best_i = max(range(len(snrs)), key=lambda i: snrs[i])
        present = snrs[best_i] >= self.threshold_db
        self._votes.append(present)
        return {
            "ready": True,
            "frames": self.frames,
            "present": (sum(self._votes) >= (self.majority + 1) // 2
                        and len(self._votes) >= self.majority),
            "snr_db": round(snrs[best_i], 2),
            "gate_m": self.ranges_m[best_i],
            "doppler_hz": round(peak_freq[best_i], 2),
            "snr_by_gate": [round(v, 2) for v in snrs],
        }
