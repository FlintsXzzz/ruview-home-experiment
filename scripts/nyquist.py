#!/usr/bin/env python3
"""Nyquist guard: refuse spectral claims the sample rate cannot support.

A sampling rate ``fs`` only observes frequencies below ``fs/2``. Breathing
sits at 0.1-0.5 Hz and heart rate at 0.8-2 Hz, so a 1 Hz presence log can at
best support a breathing claim and can never support heart rate. This module
makes that check explicit and machine-readable for the gates.

Usage:
  python3 scripts/nyquist.py --fs 2.5
  python3 scripts/nyquist.py --check frames.jsonl [--key ts] [--json]
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

#: Breathing band in Hz (6-30 breaths/min).
BREATHING_BAND_HZ = (0.1, 0.5)
#: Heart-rate band in Hz (48-120 bpm).
HEART_BAND_HZ = (0.8, 2.0)
#: Keep claims below this fraction of Nyquist (filter roll-off, not a brick wall).
SAFETY = 0.9


def max_observable_hz(fs: float) -> float:
    """Nyquist frequency: the highest frequency a sampler can represent."""
    return max(0.0, float(fs) / 2.0)


def band_supported(band, fs: float, safety: float = SAFETY) -> bool:
    """True when the whole band sits below ``safety * Nyquist``."""
    lo, hi = band
    if hi <= lo or fs <= 0:
        return False
    return hi <= max_observable_hz(fs) * safety


def estimate_fs(timestamps) -> float:
    """Median-rate estimate from timestamps (0.0 when unknowable)."""
    ts = sorted(float(t) for t in timestamps if t is not None)
    deltas = [b - a for a, b in zip(ts, ts[1:]) if b > a]
    if not deltas:
        return 0.0
    return 1.0 / statistics.median(deltas)


def check(fs: float, safety: float = SAFETY,
          breathing_band=None, heart_band=None) -> dict:
    """Machine-readable feasibility report for one sample rate.

    Bands default to the module constants but can come from
    ``config/gates.json`` so the gate and the guard never disagree.
    """
    b_band = tuple(breathing_band or BREATHING_BAND_HZ)
    h_band = tuple(heart_band or HEART_BAND_HZ)
    nyq = max_observable_hz(fs)
    return {
        "fs_hz": round(float(fs), 3),
        "nyquist_hz": round(nyq, 3),
        "breathing_band_hz": list(b_band),
        "heart_band_hz": list(h_band),
        "breathing": band_supported(b_band, fs, safety),
        "heart_rate": band_supported(h_band, fs, safety),
    }


def timestamps_from_jsonl(path, key: str = "ts"):
    """Yield numeric timestamps from a JSONL file (rows without one are skipped)."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        val = obj.get(key)
        try:
            if val is not None:
                yield float(val)
        except (TypeError, ValueError):
            continue


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--fs", type=float, help="sample rate in Hz")
    src.add_argument("--check", help="JSONL file to estimate the rate from")
    ap.add_argument("--key", default="ts", help="timestamp key for --check")
    ap.add_argument("--config", default=None,
                    help="gates.json providing bands and the safety factor")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    safety, b_band, h_band = SAFETY, None, None
    if args.config:
        try:
            cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        safety = float(cfg.get("nyquist_safety", safety))
        b_band = cfg.get("breathing_band_hz")
        h_band = cfg.get("heart_band_hz")

    if args.check:
        try:
            fs = estimate_fs(timestamps_from_jsonl(args.check, args.key))
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if fs <= 0:
            print("error: no usable timestamps in the file", file=sys.stderr)
            return 2
    else:
        fs = args.fs

    rep = check(fs, safety=safety, breathing_band=b_band, heart_band=h_band)
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        mark = lambda ok: "yes" if ok else "NO"
        print(f"fs                {rep['fs_hz']:g} Hz")
        print(f"Nyquist           {rep['nyquist_hz']:g} Hz")
        print(f"breathing band    {rep['breathing_band_hz'][0]}-{rep['breathing_band_hz'][1]} Hz -> {mark(rep['breathing'])}")
        print(f"heart-rate band   {rep['heart_band_hz'][0]}-{rep['heart_band_hz'][1]} Hz -> {mark(rep['heart_rate'])}")
        if not rep["breathing"]:
            print("verdict           sample rate too low for any breathing claim")
        elif not rep["heart_rate"]:
            print("verdict           breathing-band claims only; heart rate is above Nyquist")
    return 0 if rep["breathing"] else 1


if __name__ == "__main__":
    sys.exit(main())
