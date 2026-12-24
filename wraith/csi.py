"""Genuine-CSI analytics: the RuView / WiFi-DensePose-inspired DSP layer.

This module only ever consumes real CSI rows. It never derives CSI from RSSI,
and every output stays a labelled heuristic with a confidence - no pose, no
identity, no heart rate, no imaging.

The row schema is the one ``scripts/scope.py`` and ``scripts/csi_receiver.py``
already speak::

    {"ts": 1712345678.0, "node_id": 1,
     "amplitudes": [12.0, 13.5, ...], "phases": [0.1, -0.2, ...],
     "rssi": -57, "seq": 42}

Algorithms (all pure Python, all unit-testable):

* **Phase sanitization** - unwrap, remove the linear slope across subcarriers
  (sampling-frequency / packet-detection delay) and the median offset (carrier
  frequency offset), following SpotFi's phase-cleaning idea.
* **Conjugate ratio** - ``H1 * conj(H2)`` for two antennas: amplitudes multiply,
  phases subtract, cancelling CFO/SFO while keeping environment phase.
* **Hampel despike** - per-series median/MAD outlier rejection.
* **Subcarrier selection** - rank subcarriers by motion/static variance ratio
  (WiDance) and keep the top-K most motion-sensitive ones.
* **Spectrogram / spectrum** - Goertzel power over a frequency grid.
* **Band energies** - breathing (0.1-0.5 Hz) and motion (0.5-4 Hz), bounded by
  Nyquist.
* **Breathing estimate** - spectral peak in the breathing band with a
  peak-share confidence; suppressed while the body is moving. Heuristic, not a
  medical device.
* **Doppler profile** - power spectrum aggregated across subcarriers (a
  BVP-lite relative cue, not a velocity in m/s).
* **Fresnel modulation** - expected amplitude swing for a chest displacement,
  used to explain detectability, never as a detector.

Physics ceiling: one antenna has no bearing, and range resolution is ``c/2B``
(7.5 m at 20 MHz). Breathing is near the noise floor; HR, pose, identity and
imaging are not reachable from CSI amplitude alone.
"""

from __future__ import annotations

import json
import math
import random
import socket
import time
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Sequence, Tuple
from collections import deque

from .dsp import goertzel_power

#: Breathing band (0.1-0.5 Hz == 6-30 breaths/min).
BREATHING_BAND: Tuple[float, float] = (0.1, 0.5)
#: Motion band. Bounded in practice by Nyquist (fs/2).
MOTION_BAND: Tuple[float, float] = (0.5, 4.0)
#: Speed of light, m/s (for the range-resolution note).
C = 299_792_458.0


# --------------------------------------------------------------------------
# small numerics
# --------------------------------------------------------------------------
def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _median(values: Sequence[float]) -> float:
    s = sorted(values)
    n = len(s)
    if n == 0:
        return 0.0
    mid = n // 2
    return float(s[mid]) if n % 2 else (s[mid - 1] + s[mid]) / 2.0


def _var(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    m = _mean(values)
    return sum((v - m) ** 2 for v in values) / (n - 1)


def detrend_linear(values: Sequence[float]) -> List[float]:
    """Remove the mean and the least-squares linear trend.

    Slow amplitude drift (AGC, thermal, a person settling) otherwise dominates
    the low end of every band, including the breathing band.
    """
    n = len(values)
    if n == 0:
        return []
    if n < 2:
        return [values[0] - values[0]]
    mean_i = (n - 1) / 2.0
    mean_v = _mean(values)
    num = sum((i - mean_i) * (v - mean_v) for i, v in enumerate(values))
    den = sum((i - mean_i) ** 2 for i in range(n)) or 1.0
    slope = num / den
    return [v - mean_v - slope * (i - mean_i) for i, v in enumerate(values)]


# --------------------------------------------------------------------------
# row parsing
# --------------------------------------------------------------------------
def parse_row(row) -> Optional[dict]:
    """Validate and normalize one CSI row; ``None`` when unusable.

    Never invents missing fields: phases stay ``None`` if absent or the wrong
    length, rssi stays ``None`` if absent.
    """
    if not isinstance(row, dict):
        return None
    amps = row.get("amplitudes")
    if not isinstance(amps, (list, tuple)) or len(amps) < 2:
        return None
    try:
        amps = [float(a) for a in amps]
        ts = float(row.get("ts") or 0.0)
    except (TypeError, ValueError):
        return None
    phases = row.get("phases")
    if isinstance(phases, (list, tuple)) and len(phases) == len(amps):
        try:
            phases = [float(p) for p in phases]
        except (TypeError, ValueError):
            phases = None
    else:
        phases = None
    rssi = row.get("rssi")
    try:
        rssi = float(rssi) if rssi is not None else None
    except (TypeError, ValueError):
        rssi = None
    return {"ts": ts, "node_id": row.get("node_id", 0), "amplitudes": amps,
            "phases": phases, "rssi": rssi,
            "synthetic": bool(row.get("synthetic"))}


# --------------------------------------------------------------------------
# phase cleaning (SpotFi-style)
# --------------------------------------------------------------------------
def unwrap_phase(phases: Sequence[float]) -> List[float]:
    """Remove 2π discontinuities so phase is continuous across subcarriers."""
    out: List[float] = []
    prev = 0.0
    for p in phases:
        while p - prev > math.pi:
            p -= 2.0 * math.pi
        while p - prev < -math.pi:
            p += 2.0 * math.pi
        out.append(p)
        prev = p
    return out


def sanitize_phase(phases: Sequence[float]) -> List[float]:
    """Unwrap, remove the linear slope across subcarriers and the median
    offset. What remains is environment phase, not radio-chain phase."""
    if not phases:
        return []
    un = unwrap_phase(phases)
    n = len(un)
    if n < 3:
        med = _median(un)
        return [p - med for p in un]
    mean_i = (n - 1) / 2.0
    mean_p = _mean(un)
    num = sum((i - mean_i) * (p - mean_p) for i, p in enumerate(un))
    den = sum((i - mean_i) ** 2 for i in range(n)) or 1.0
    slope = num / den
    med = _median(un)
    return [p - med - slope * (i - mean_i) for i, p in enumerate(un)]


def conjugate_ratio(amp1: Sequence[float], phase1: Sequence[float],
                    amp2: Sequence[float], phase2: Sequence[float]
                    ) -> Tuple[List[float], List[float]]:
    """``H1 * conj(H2)``: amplitudes multiply, phases subtract.

    Cancels CFO/SFO/packet-detection-delay shared by both antennas while
    preserving the environment-induced phase difference.
    """
    n = min(len(amp1), len(amp2), len(phase1), len(phase2))
    return ([amp1[i] * amp2[i] for i in range(n)],
            [phase1[i] - phase2[i] for i in range(n)])


# --------------------------------------------------------------------------
# filtering / feature selection
# --------------------------------------------------------------------------
def hampel_series(values: Sequence[float], window: int = 7,
                  k: float = 3.0) -> List[float]:
    """Rolling Hampel filter over a scalar series (median/MAD based)."""
    win = max(3, int(window) | 1)
    buf: Deque[float] = deque(maxlen=win)
    out: List[float] = []
    for x in values:
        buf.append(x)
        if len(buf) < 3:
            out.append(x)
            continue
        med = _median(buf)
        mad = _median([abs(v - med) for v in buf]) * 1.4826
        out.append(med if mad > 1e-9 and abs(x - med) > k * mad else x)
    return out


def variance_ratio_select(matrix: Sequence[Sequence[float]], k: int = 10,
                          static_rows: Optional[int] = None) -> List[int]:
    """Index the top-K subcarriers by motion/static variance ratio.

    ``matrix`` is time × subcarrier amplitudes. The first ``static_rows`` rows
    (default: half) are treated as the quiet baseline. Subcarriers sitting in
    multipath nulls barely respond; selecting by ratio is WiDance's idea.
    """
    if not matrix:
        return []
    n_sc = min(len(r) for r in matrix)
    if n_sc <= 0:
        return []
    split = static_rows if static_rows is not None else max(1, len(matrix) // 2)
    split = max(1, min(split, len(matrix) - 1)) if len(matrix) > 1 else len(matrix)
    static = matrix[:split] or matrix
    motion = matrix[split:] or matrix
    scored = []
    for j in range(n_sc):
        vs = _var([r[j] for r in static])
        vm = _var([r[j] for r in motion])
        scored.append((vm / (vs + 1e-9), j))
    scored.sort(key=lambda t: (-t[0], t[1]))
    return [j for _, j in scored[:max(1, min(int(k), n_sc))]]


# --------------------------------------------------------------------------
# spectral helpers
# --------------------------------------------------------------------------
def frequency_grid(fs: float, lo: float = 0.1, hi: Optional[float] = None,
                   step: float = 0.02) -> List[float]:
    """Frequencies from ``lo`` to ``hi`` (Nyquist-bounded), inclusive-ish."""
    if fs <= 0:
        return []
    top = min(hi if hi is not None else fs / 2.0 * 0.95, fs / 2.0 * 0.95)
    if top < lo:
        return []
    out: List[float] = []
    f = lo
    while f <= top + 1e-9:
        out.append(round(f, 4))
        f += step
    return out


def power_spectrum(series: Sequence[float], fs: float,
                   freqs: Sequence[float]) -> List[float]:
    """Goertzel power at each frequency (normalized to ~1 for a pure tone)."""
    return [goertzel_power(series, f, fs) for f in freqs]


def band_power(spectrum: Sequence[float], freqs: Sequence[float],
               lo: float, hi: float) -> float:
    return sum(p for f, p in zip(freqs, spectrum) if lo <= f <= hi)


def spectral_peak(spectrum: Sequence[float], freqs: Sequence[float],
                  lo: float, hi: float) -> Tuple[float, float]:
    """(frequency, power) of the strongest bin inside [lo, hi]."""
    best = (0.0, 0.0)
    for f, p in zip(freqs, spectrum):
        if lo <= f <= hi and p > best[1]:
            best = (f, p)
    return best


def breathing_estimate(series: Sequence[float], fs: float,
                       min_seconds: float = 8.0) -> Tuple[float, float]:
    """(breaths/min, confidence 0..1) from one amplitude track.

    Heuristic only: needs ≥8 s and fs > 0.6 Hz, reads the breathing-band
    spectral peak and scores it by its share of in-band power. Not a medical
    device and not heart rate.
    """
    n = len(series)
    if fs <= 0.6 or n < max(8, int(min_seconds * fs)):
        return 0.0, 0.0
    series = detrend_linear(series)
    freqs = frequency_grid(fs, BREATHING_BAND[0], BREATHING_BAND[1], 0.01)
    if not freqs:
        return 0.0, 0.0
    spec = power_spectrum(series, fs, freqs)
    hz, peak = spectral_peak(spec, freqs, *BREATHING_BAND)
    band = band_power(spec, freqs, *BREATHING_BAND)
    if band <= 1e-12 or hz <= 0:
        return 0.0, 0.0
    share = peak / band                      # how dominant the peak is
    presence = min(1.0, band / (sum(spec) / max(1, len(spec)) * 3.0 + 1e-12))
    return hz * 60.0, max(0.0, min(1.0, share * presence))


def doppler_profile(matrix: Sequence[Sequence[float]], fs: float,
                    lo: float = 0.2, hi: Optional[float] = None,
                    step: float = 0.05) -> Tuple[List[float], List[float]]:
    """Aggregate power spectrum across subcarriers: (freqs, powers).

    A relative activity cue (walking shows higher-frequency power than
    sitting), not a metric velocity.
    """
    freqs = frequency_grid(fs, lo, hi, step)
    if not matrix or not freqs:
        return [], []
    n_sc = min(len(r) for r in matrix)
    total = [0.0] * len(freqs)
    for j in range(n_sc):
        series = [r[j] for r in matrix]
        for i, f in enumerate(freqs):
            total[i] += goertzel_power(series, f, fs)
    return freqs, total


def fresnel_modulation(displacement_m: float,
                       wavelength_m: float = 0.125) -> float:
    """Relative amplitude swing ``|sin(2π·2d/λ)|`` for a chest displacement.

    At 2.4 GHz (λ=12.5 cm) a 5 mm breath gives a small swing - which is exactly
    why breathing is near the noise floor and why RSSI cannot see it.
    """
    if wavelength_m <= 0:
        return 0.0
    return abs(math.sin(2.0 * math.pi * 2.0 * displacement_m / wavelength_m))


def range_resolution_m(bandwidth_hz: float) -> float:
    """``c/2B`` - the honest spatial resolution limit of a WiFi band."""
    if bandwidth_hz <= 0:
        return float("inf")
    return C / (2.0 * bandwidth_hz)


# --------------------------------------------------------------------------
# analyzer
# --------------------------------------------------------------------------
@dataclass
class CsiSnapshot:
    active: bool = False
    source: str = ""
    synthetic: bool = False
    nodes: int = 0
    subcarriers: int = 0
    fs: float = 0.0
    nyquist_hz: float = 0.0
    rows: int = 0
    motion: float = 0.0          # coefficient of variation of the track
    breathing_bpm: float = 0.0
    breathing_conf: float = 0.0
    doppler_hz: float = 0.0
    breathing_band: float = 0.0
    motion_band: float = 0.0
    selected: List[int] = field(default_factory=list)
    spectrum_freqs: List[float] = field(default_factory=list)
    spectrum: List[float] = field(default_factory=list)
    # Two-antenna only: CFO/SFO-cancelled phase-change diagnostic. Zero when
    # the stream has a single chain (the common laptop case).
    conj_phase_rms: float = 0.0
    conj_pairs: int = 0

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["selected"] = list(self.selected)
        d["spectrum"] = list(self.spectrum)
        d["spectrum_freqs"] = list(self.spectrum_freqs)
        return d


class _NodeState:
    def __init__(self, capacity: int):
        self.ts: Deque[float] = deque(maxlen=capacity)
        self.amps: Deque[List[float]] = deque(maxlen=capacity)
        self.phases: Deque[List[float]] = deque(maxlen=capacity)
        self.fs = 0.0
        self.prev_phase = None

    def push(self, row: dict) -> None:
        self.ts.append(row["ts"])
        self.amps.append(row["amplitudes"])
        if row["phases"] is not None:
            self.phases.append(row["phases"])
        self._update_fs()

    def _update_fs(self) -> None:
        ts = list(self.ts)[-21:]
        deltas = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
        if deltas:
            med = deltas[len(deltas) // 2]
            if med > 0:
                self.fs = max(0.5, min(1.0 / med, 200.0))


class CsiAnalyzer:
    """Incremental CSI feature extractor fed one row at a time.

    Every number it exposes is a heuristic over genuine CSI. With no rows it
    reports ``active=False`` and the UI shows the locked tier.
    """

    def __init__(self, window: int = 2048, top_k: int = 12,
                 compute_every: int = 4, default_fs: float = 20.0,
                 analysis_seconds: float = 10.0):
        self.window = max(64, int(window))
        # Analyse the last N seconds, not the last N samples: at 62.5 Hz a
        # 256-sample buffer is only 4 s, below the 8 s breathing minimum.
        self.analysis_seconds = max(8.0, float(analysis_seconds))
        self.top_k = max(1, int(top_k))
        self.compute_every = max(1, int(compute_every))
        self.default_fs = default_fs
        self.nodes: Dict[str, _NodeState] = {}
        self.rows = 0
        self.synthetic = False
        self.source = ""
        self._snap = CsiSnapshot()
        # The spectrum is a display element: refresh it at most once per
        # simulated second instead of on every recompute.
        self._last_spec_ts = -1e9
        self._spec_freqs: List[float] = []
        self._spec_powers: List[float] = []
        # Cross-antenna conjugate-pair state (only populated for 2+ chains
        # whose rows share a timestamp, e.g. Nexmon core/spatial chains).
        self._conj_prev: Dict[Tuple[str, str], List[float]] = {}
        self._conj_rms = 0.0
        self._conj_pairs = 0

    # -- ingest ----------------------------------------------------------
    def push(self, row, now: Optional[float] = None) -> CsiSnapshot:
        parsed = parse_row(row)
        if parsed is None:
            return self._snap
        self.rows += 1
        if parsed["synthetic"]:
            self.synthetic = True
        node = self.nodes.setdefault(str(parsed["node_id"]),
                                     _NodeState(self.window))
        node.push(parsed)
        self._cross_antenna(str(parsed["node_id"]), parsed)
        if self.rows % self.compute_every == 0:
            self._recompute()
        return self._snap

    # -- two-antenna conjugate diagnostic --------------------------------
    def _cross_antenna(self, key: str, row: dict) -> None:
        """Track ``H1 * conj(H2)`` between chains captured in the same frame.

        Only runs when two different ``node_id`` chains carry phases with equal
        length at nearly the same timestamp (e.g. Nexmon core/spatial chains).
        The conjugate product cancels shared CFO/SFO and packet-detection
        delay; the circular temporal difference of its phase then isolates
        environment-induced change. This is a diagnostic, not a presence or
        breathing detector, and stays zero for single-chain streams.
        """
        ph = row["phases"]
        if not ph:
            return
        ts = row["ts"]
        for other_key, other in self.nodes.items():
            if other_key == key or not other.phases:
                continue
            if abs(ts - other.ts[-1]) > 0.05:
                continue
            other_ph = other.phases[-1]
            if len(ph) != len(other_ph):
                continue
            _amps, dphi = conjugate_ratio(
                row["amplitudes"], unwrap_phase(ph),
                other.amps[-1], unwrap_phase(other_ph))
            pair = (min(key, other_key), max(key, other_key))
            prev = self._conj_prev.get(pair)
            if prev is not None:
                delta = [(a - b + math.pi) % (2.0 * math.pi) - math.pi
                         for a, b in zip(dphi, prev)]
                self._conj_rms = math.sqrt(_mean([x * x for x in delta])) / math.pi
                self._conj_pairs += 1
            self._conj_prev[pair] = dphi
            break

    # -- compute ---------------------------------------------------------
    def _recompute(self) -> None:
        best = None   # (conf, bpm, matrix, selected, fs, freqs, powers)
        max_motion = 0.0
        max_sc = 0
        max_fs = 0.0

        for node in self.nodes.values():
            fs = node.fs or self.default_fs
            # Warm-up: the Hampel filter and EMA baseline need a moment to
            # settle, and scoring those first samples produced a large
            # startup spike on real recordings.
            if len(node.amps) < max(16, int(fs * 2.0)):
                continue
            cap = max(32, min(len(node.amps), int(fs * self.analysis_seconds)))
            matrix = list(node.amps)[-cap:]
            n_sc = min(len(r) for r in matrix)
            max_sc = max(max_sc, n_sc)
            max_fs = max(max_fs, fs)
            k = min(self.top_k, n_sc)
            selected = variance_ratio_select(matrix, k=k)
            if not selected:
                continue
            # Per-subcarrier features: a moving body perturbs some subcarriers
            # strongly and others weakly (frequency-selective fading), and
            # their deviations have mixed signs - averaging them first cancels
            # the very signal we want. Measured on real Intel-CSI recordings:
            # the mean-based metric gave empty ~= walking, the per-subcarrier
            # max separates them (walking window std 32 vs ~22 baseline).
            raw_mean = abs(_mean([v for r in matrix for v in r[:n_sc]])) or 1.0
            best_rms = 0.0
            best_series = None
            best_var = -1.0
            for j in selected:
                col = detrend_linear(hampel_series([r[j] for r in matrix]))
                v = _var(col)
                best_rms = max(best_rms, math.sqrt(max(0.0, v)))
                if v > best_var:
                    best_var, best_series = v, col
            cv = best_rms / raw_mean
            max_motion = max(max_motion, cv)

            if node.phases:
                ph = sanitize_phase(node.phases[-1])
                # Temporal phase change is motion; the spatial spread across
                # subcarriers is a static property of the channel and would
                # otherwise dominate the metric at a constant value.
                if ph and node.prev_phase is not None \
                        and len(ph) == len(node.prev_phase):
                    delta = [a - b for a, b in zip(ph, node.prev_phase)]
                    max_motion = max(
                        max_motion,
                        math.sqrt(_mean([x * x for x in delta])) / math.pi)
                node.prev_phase = ph

            bpm, conf = breathing_estimate(best_series, fs)
            # Can't read breathing while the body is moving.
            if cv > 0.15:
                conf = 0.0
            if best is None or conf > best[0]:
                now = node.ts[-1] if node.ts else 0.0
                if now - self._last_spec_ts >= 1.0 or not self._spec_powers:
                    # Doppler profile over the selected subcarriers only, and
                    # only up to the motion band, to keep the O(freqs x
                    # subcarriers x window) cost small enough for the loop.
                    sub_matrix = [[r[j] for j in selected] for r in matrix]
                    self._spec_freqs, self._spec_powers = doppler_profile(
                        sub_matrix, fs, hi=min(MOTION_BAND[1], fs / 2.0 * 0.95))
                    self._last_spec_ts = now
                best = (conf, bpm, selected, fs,
                        self._spec_freqs, self._spec_powers)

        if best is None:
            self._snap = CsiSnapshot(
                active=True, source=self.source, synthetic=self.synthetic,
                nodes=len(self.nodes), subcarriers=max_sc, fs=max_fs,
                nyquist_hz=round(max_fs / 2.0, 2),
                rows=self.rows, motion=round(max_motion, 4),
                conj_phase_rms=round(self._conj_rms, 4),
                conj_pairs=self._conj_pairs)
            return

        conf, bpm, selected, fs, freqs, powers = best
        peak_hz, _peak = spectral_peak(
            powers, freqs, MOTION_BAND[0], min(MOTION_BAND[1], fs / 2.0))
        breath_band = band_power(powers, freqs, *BREATHING_BAND)
        motion_band = band_power(powers, freqs, *MOTION_BAND)
        # Keep the display spectrum small and shape-preserving.
        step = max(1, len(freqs) // 40)
        self._snap = CsiSnapshot(
            active=True, source=self.source, synthetic=self.synthetic,
            nodes=len(self.nodes), subcarriers=max_sc, fs=round(fs, 2),
            nyquist_hz=round(fs / 2.0, 2),
            rows=self.rows, motion=round(max_motion, 4),
            breathing_bpm=round(bpm, 1), breathing_conf=round(conf, 2),
            doppler_hz=round(peak_hz, 2),
            breathing_band=round(breath_band, 4),
            motion_band=round(motion_band, 4),
            selected=selected,
            spectrum_freqs=[round(f, 2) for f in freqs[::step]],
            spectrum=[round(p, 5) for p in powers[::step]],
            conj_phase_rms=round(self._conj_rms, 4),
            conj_pairs=self._conj_pairs)

    def snapshot(self) -> CsiSnapshot:
        return self._snap


# --------------------------------------------------------------------------
# CSI sources (no extra hardware required by any of them)
# --------------------------------------------------------------------------
class CsiSource:
    """Yields CSI rows (dicts) without blocking the sensing loop."""

    name = "csi"
    synthetic = False

    def read_one(self) -> Optional[dict]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class FileCsiSource(CsiSource):
    """Read JSONL CSI rows written by csi_receiver.py / scope.py --record."""

    def __init__(self, path: str, follow: bool = False):
        self.path = path
        self.follow = follow
        self.name = f"file:{path}"
        self._fh = open(path, "r", encoding="utf-8", errors="replace")
        if follow:
            self._fh.seek(0, 2)  # join at end-of-file, like scope.py --follow

    def read_one(self) -> Optional[dict]:
        while True:
            line = self._fh.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                return row

    def close(self) -> None:
        try:
            self._fh.close()
        except OSError:
            pass


class UdpCsiSource(CsiSource):
    """JSON CSI rows over UDP (same schema), for laptop NICs or other hosts."""

    def __init__(self, port: int = 5006, host: str = "0.0.0.0"):
        self.port = int(port)
        self.host = host
        self.name = f"udp:{host}:{port}"
        self._sock: Optional[socket.socket] = None

    def available(self) -> bool:
        if self._sock is not None:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.setblocking(False)
        except OSError:
            return False
        self._sock = sock
        self.name = f"udp:{self.host}:{self._sock.getsockname()[1]}"
        return True

    @property
    def bound_port(self) -> Optional[int]:
        return self._sock.getsockname()[1] if self._sock is not None else None

    def read_one(self) -> Optional[dict]:
        if self._sock is None:
            return None
        try:
            data, _addr = self._sock.recvfrom(65535)
        except (BlockingIOError, InterruptedError, OSError):
            return None
        try:
            row = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            return None
        return row if isinstance(row, dict) else None

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


class DemoCsiSource(CsiSource):
    """Scripted synthetic CSI to preview the pipeline. ``[synthetic]``.

    It proves the plumbing and the graph, never the physics: rows carry
    ``synthetic: True`` and the UI badges them.
    """

    name = "demo"
    synthetic = True

    def __init__(self, fs: float = 20.0, n_subcarriers: int = 56,
                 seed: Optional[int] = None):
        self.fs = max(1.0, float(fs))
        self.n = max(2, int(n_subcarriers))
        self.rng = random.Random(seed)
        self.i = 0
        self.t0 = time.time()

    def read_one(self) -> Optional[dict]:
        t = self.i / self.fs
        self.i += 1
        breathing = math.sin(2 * math.pi * 0.25 * t)          # 15 bpm
        walking = 1.0 if 18.0 <= (t % 30.0) < 24.0 else 0.0
        amps, phases = [], []
        for j in range(self.n):
            ripple = 0.6 * math.sin(2 * math.pi * (j / self.n) * 3
                                   + 2 * math.pi * 0.25 * t)
            walk = walking * 6.0 * math.sin(t * 7.0 + j * 0.3)
            amps.append(20.0 + 2.0 * breathing + walk + ripple
                        + self.rng.gauss(0, 0.3))
            phases.append(0.3 * math.sin(2 * math.pi * j / self.n)
                          + self.rng.gauss(0, 0.1))
        # Simulated clock, not wall time: the analyzer derives fs from ts.
        return {"ts": self.t0 + t, "node_id": 0, "amplitudes": amps,
                "phases": phases, "rssi": -50.0, "synthetic": True}
