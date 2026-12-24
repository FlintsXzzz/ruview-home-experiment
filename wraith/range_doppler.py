"""Range-Doppler analysis for genuine complex CSI (pure Python, no numpy).

This is an *offline analysis* layer for calibrated complex CSI (I/Q) from
monostatic COTS laptop NICs (e.g. 160 MHz / 512 subcarriers) or any other
source that supplies real ``amplitudes`` and ``phases``. It never synthesizes
CSI and never turns RSSI into CSI.

Physics
-------
* A subcarrier spaced ``B / N`` Hz apart maps to a round-trip delay step of
  ``1 / B`` seconds, i.e. a one-way range step of ``c / (2 B)`` metres
  (0.9375 m at 160 MHz). An inverse FFT along subcarriers gives the delay
  profile; bins near zero are direct-path / self-interference clutter.
* A target moving radially at ``v`` m/s produces a Doppler shift
  ``f_d = 2 v / lambda``; a phase ramp across time frames. A Hann-windowed
  FFT along time in each delay bin gives the range-Doppler power map.
* A static background (median complex channel over a quiet reference period)
  is subtracted before the transforms, so static multipath and the monostatic
  self-interference term are suppressed.

Status: a **heuristic** exposed for research and dataset evaluation. Its
``motion_ratio`` is not a calibrated presence gate; see docs/datasets.md for
the measured result on the public monostatic-laptop dataset.
"""

from __future__ import annotations

import math
import statistics
from typing import List, Sequence

C = 299_792_458.0


def fft(values: Sequence[complex], inverse: bool = False) -> List[complex]:
    """Iterative radix-2 Cooley-Tukey FFT (power-of-two length only)."""
    n = len(values)
    if n == 0 or (n & (n - 1)):
        raise ValueError("FFT length must be a positive power of two")
    if n == 1:
        return [complex(values[0])]
    a = list(values)
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            a[i], a[j] = a[j], a[i]
    sign = 1.0 if inverse else -1.0
    length = 2
    while length <= n:
        ang = sign * 2.0 * math.pi / length
        wlen = complex(math.cos(ang), math.sin(ang))
        half = length // 2
        for i in range(0, n, length):
            w = 1 + 0j
            for k in range(half):
                u = a[i + k]
                v = a[i + k + half] * w
                a[i + k] = u + v
                a[i + k + half] = u - v
                w *= wlen
        length *= 2
    if inverse:
        a = [v / n for v in a]
    return a


def complex_frame(amplitudes: Sequence[float],
                  phases: Sequence[float]) -> List[complex]:
    """Convert equal-length amplitude/phase arrays into complex H(f)."""
    if len(amplitudes) != len(phases):
        raise ValueError("amplitudes and phases must have equal length")
    return [complex(a * math.cos(p), a * math.sin(p))
            for a, p in zip(amplitudes, phases)]


def background_reference(frames: Sequence[Sequence[complex]]) -> List[complex]:
    """Per-subcarrier median complex channel from quiet reference frames.

    The median rejects occasional moving frames inside the reference period.
    """
    if not frames:
        raise ValueError("background needs at least one frame")
    n = len(frames[0])
    if n == 0 or (n & (n - 1)):
        raise ValueError("subcarrier count must be a positive power of two")
    return [complex(statistics.median(f[j].real for f in frames),
                    statistics.median(f[j].imag for f in frames))
            for j in range(n)]


def range_doppler(
    frames: Sequence[Sequence[complex]],
    background: Sequence[complex],
    fs: float,
    bandwidth_hz: float,
    n_doppler: int = 64,
    range_lo: float = 0.5,
    range_hi: float = 8.0,
    doppler_lo: float = 0.8,
    doppler_hi: float = 25.0,
) -> dict:
    """Compute the range-Doppler power map and a motion-band ratio.

    ``frames`` is a window of equal-length complex subcarrier vectors
    (typically 64 consecutive packets at ~100 Hz). Returns a dict with
    ``ranges_m``, ``doppler_hz``, ``power`` (``[range_bin][doppler_bin]``),
    ``motion_ratio``, ``motion_power`` and ``noise_power``.

    ``motion_ratio`` is the power in the target range / Doppler band divided by
    the near-zero-Doppler clutter power in the same range bins. It is a
    relative cue, not a calibrated probability of presence.
    """
    if not frames or fs <= 0 or bandwidth_hz <= 0:
        raise ValueError("frames must be non-empty and fs/bandwidth positive")
    n = len(background)
    if n == 0 or (n & (n - 1)):
        raise ValueError("subcarrier count must be a positive power of two")
    # Cannot resolve more Doppler bins than samples in the time window.
    while n_doppler > len(frames):
        n_doppler //= 2
    if len(frames) < 2 or n_doppler < 2:
        raise ValueError("need >= 2 frames for a Doppler FFT")
    if any(len(f) != n for f in frames):
        raise ValueError("all frames must have the background's length")

    hann = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (len(frames) - 1))
            for i in range(len(frames))]
    bin_series: List[List[complex]] = [[] for _ in range(n)]
    for t, frame in enumerate(frames):
        diff = [frame[j] - background[j] for j in range(n)]
        impulse = fft(diff, inverse=True)
        w = hann[t]
        for k in range(n):
            bin_series[k].append(impulse[k] * w)
    power = [[abs(v) ** 2 for v in fft(series)] for series in bin_series]

    step_m = C / (2.0 * bandwidth_hz)
    ranges_m = [k * step_m for k in range(n)]
    doppler_hz = [(k if k < n_doppler // 2 else k - n_doppler) * fs / n_doppler
                  for k in range(n_doppler)]
    motion_power = 0.0
    noise_power = 0.0
    for k, r in enumerate(ranges_m):
        if not (range_lo <= r <= range_hi):
            continue
        for j, f in enumerate(doppler_hz):
            if doppler_lo <= abs(f) <= doppler_hi:
                motion_power += power[k][j]
            elif abs(f) < 0.4:
                noise_power += power[k][j]
    return {
        "ranges_m": ranges_m,
        "doppler_hz": doppler_hz,
        "power": power,
        "range_step_m": round(step_m, 4),
        "doppler_step_hz": round(fs / n_doppler, 4),
        "motion_power": motion_power,
        "noise_power": noise_power,
        "motion_ratio": round(motion_power / (noise_power + 1e-9), 4),
    }


def window_scores(
    frames: Sequence[Sequence[complex]],
    background: Sequence[complex],
    fs: float,
    bandwidth_hz: float,
    window: int = 64,
    hop: int = 32,
    **kwargs,
):
    """Yield ``(start_index, score_dict)`` over sliding windows."""
    if window < 4 or hop < 1:
        raise ValueError("window >= 4 and hop >= 1 required")
    for start in range(0, max(0, len(frames) - window + 1), hop):
        chunk = frames[start:start + window]
        res = range_doppler(chunk, background, fs, bandwidth_hz, **kwargs)
        # Keep the map out of the streaming result unless asked for.
        yield start, {k: v for k, v in res.items()
                      if k not in ("ranges_m", "doppler_hz", "power")}
