#!/usr/bin/env python3
"""Micro-benchmarks for the sensing core: throughput, not accuracy.

These numbers say how fast the code runs on this machine - never how well it
senses. Useful for catching accidental O(n^2) work in the DSP or the CSI
window as the code grows.

Usage:
  python3 scripts/bench.py
  python3 scripts/bench.py --seconds 2 --fs 100 --json
"""

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.csi import CsiAnalyzer, DemoCsiSource              # noqa: E402
from wraith.dsp import AnomalyZScore, Hampel, LinkProcessor    # noqa: E402
from wraith.fusion import fuse_energy, sector_energies         # noqa: E402
from wraith.state import RoomState                             # noqa: E402


def bench_csi(seconds=5.0, fs=100.0, n_sc=64, seed=0):
    """Rows per second through the full CSI feature extractor."""
    src = DemoCsiSource(fs=fs, n_subcarriers=n_sc, seed=seed)
    analyzer = CsiAnalyzer()
    # The analyzer needs ~2 s of warm-up before it scores anything; pad short
    # runs so the reported feature counts are meaningful.
    n = max(int(seconds * fs), int(fs * 2.5))
    t = time.perf_counter()
    for _ in range(n):
        analyzer.push(src.read_one())
    dt = time.perf_counter() - t
    snap = analyzer.snapshot()
    return {"rows": n, "seconds": round(dt, 3),
            "rows_per_s": round(n / dt, 1),
            "subcarriers": snap.subcarriers,
            "selected": len(snap.selected)}


def bench_dsp(seconds=5.0, n_links=8, seed=1):
    """Per-tick RSSI DSP + fusion + state at the default 2.5 Hz rate."""
    import random
    rng = random.Random(seed)
    procs = [LinkProcessor(f"02:00:00:00:00:{i:02x}", fs=2.5)
             for i in range(n_links)]
    anomaly, room = AnomalyZScore(), RoomState()
    n = max(1, int(seconds * 2.5))
    t = time.perf_counter()
    for _ in range(n):
        for p in procs:
            p.push(-50.0 + rng.gauss(0, 1.5), calibrating=False)
        stats = {p.stats.bssid: p.stats for p in procs}
        fused, _ = fuse_energy(stats)
        sector_energies(stats, list(stats))
        z, _ = anomaly.push(fused)
        room.update(fused)
    dt = time.perf_counter() - t
    return {"ticks": n, "seconds": round(dt, 3),
            "ticks_per_s": round(n / dt, 1), "links": n_links}


def bench_filters(seconds=2.0, seed=2):
    """Hampel over a noisy 128-sample window, repeatedly."""
    import random
    rng = random.Random(seed)
    hampel = Hampel()
    n = max(1, int(seconds * 1000))
    t = time.perf_counter()
    for _ in range(n):
        hampel.push(-50.0 + rng.gauss(0, 2.0))
    dt = time.perf_counter() - t
    return {"pushes": n, "seconds": round(dt, 3),
            "pushes_per_s": round(n / dt, 1)}


def run_all(seconds=5.0, fs=100.0, n_sc=64):
    return {
        "csi_analyzer": bench_csi(seconds, fs, n_sc),
        "rssi_dsp": bench_dsp(seconds),
        "hampel": bench_filters(seconds),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seconds", type=float, default=5.0)
    ap.add_argument("--fs", type=float, default=100.0)
    ap.add_argument("--subcarriers", type=int, default=64)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    result = run_all(max(0.1, args.seconds), args.fs, args.subcarriers)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("throughput (this machine; not a sensing claim)")
        for name, row in result.items():
            print(f"  {name:<14} " + "  ".join(f"{k}={v}" for k, v in row.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
