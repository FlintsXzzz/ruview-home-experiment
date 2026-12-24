#!/usr/bin/env python3
"""Benchmark Wraith's CSI motion metric on ESP32-CSI-Tool CSV recordings.

Streams ESP32-CSI-Tool CSV files (columns include ``timestamp``/``local_timestamp``
and ``csi_data`` as a JSON int array of interleaved I/Q int8 pairs), converts
each packet to amplitudes, feeds ``wraith.csi.CsiAnalyzer`` (production code),
and reports motion-score distributions per labeled case.

This is a dataset benchmark, not a live-room claim.

Example (Wallhack1.8k, Zenodo 8188999, CC-BY-4.0)::

    python3 scripts/benchmark_esp32_csi_presence.py \
        --baseline wallhack1.8k/LOS/BQ/b1.csv --label-baseline empty \
        --case walking=wallhack1.8k/LOS/BQ/w1.csv \
        --case walking+arm=wallhack1.8k/LOS/BQ/ww1.csv
"""

import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.csi import CsiAnalyzer  # noqa: E402


def _parse_csi(raw):
    """Parse ESP32-CSI-Tool csi_data: JSON array of interleaved I/Q ints."""
    arr = json.loads(raw)
    amps = []
    for i in range(0, len(arr) - 1, 2):
        re = float(arr[i])
        im = float(arr[i + 1])
        amps.append(math.sqrt(re * re + im * im))
    return amps


def _row_ts(row, fallback_index, fs):
    for key in ("timestamp", "local_timestamp", "ts", "time"):
        v = row.get(key)
        if v not in (None, ""):
            try:
                tv = float(v)
            except ValueError:
                continue
            # ESP32 local_timestamp is microseconds-ish monotonic; normalize.
            if key == "local_timestamp" and abs(tv) > 1e6:
                tv = tv / 1e6
            # Negative or clearly bogus timestamps: fall back to sample index.
            if tv < 0:
                return fallback_index / fs
            return tv
    return fallback_index / fs


def motion_series_csv(path, window=512, top_k=12, compute_every=4,
                      default_fs=100.0, analysis_seconds=10.0, warmup_s=3.0,
                      max_rows=None):
    an = CsiAnalyzer(window=window, top_k=top_k, compute_every=compute_every,
                     default_fs=default_fs, analysis_seconds=analysis_seconds)
    out = []
    n = 0
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            n += 1
            if max_rows and n > max_rows:
                break
            raw = row.get("csi_data") or row.get("data")
            if not raw:
                continue
            try:
                amps = _parse_csi(raw)
            except Exception:
                continue
            if not amps:
                continue
            ts = _row_ts(row, n - 1, default_fs)
            snap = an.push({"ts": ts, "node_id": 0, "amplitudes": amps})
            if not snap.active or ts < warmup_s:
                continue
            out.append({"ts": ts, "motion": float(snap.motion), "fs": float(snap.fs)})
    if not out:
        raise ValueError(f"no active CSI snapshots produced from {path}")
    return out, n


def summarize(series):
    motion = [s["motion"] for s in series]
    ms = sorted(motion)

    def pct(p):
        k = (len(ms) - 1) * p / 100.0
        lo = int(k)
        hi = min(lo + 1, len(ms) - 1)
        return ms[lo] + (ms[hi] - ms[lo]) * (k - lo)

    return {
        "n": len(motion),
        "mean": round(statistics.mean(motion), 4),
        "median": round(statistics.median(motion), 4),
        "p05": round(pct(5), 4),
        "p25": round(pct(25), 4),
        "p75": round(pct(75), 4),
        "p95": round(pct(95), 4),
        "max": round(max(motion), 4),
    }


def evaluate_cases(baseline_path, cases, **kw):
    base_series, base_rows = motion_series_csv(baseline_path, **kw)
    base = summarize(base_series)
    base["rows"] = base_rows
    results = []
    for name, path in cases:
        series, rows = motion_series_csv(path, **kw)
        m = summarize(series)
        m["rows"] = rows
        separated = base["p95"] < m["p25"]
        ratio = round(m["median"] / base["median"], 3) if base["median"] > 1e-6 else None
        results.append({
            "case": name,
            "motion": m,
            "separation": {
                "empty_p95_lt_motion_p25": separated,
                "motion_median_over_empty_median": ratio,
            },
            "pass": separated,
        })
    return {
        "gate": "G2-csi-dataset-benchmark",
        "tier": "benchmark",
        "source_format": "esp32-csi-tool-csv",
        "note": "Public recorded CSI scored with Wraith's production CsiAnalyzer; "
                "not live-room evidence.",
        "baseline": base,
        "cases": results,
        "pass": all(r["pass"] for r in results),
    }


def _case_arg(s):
    if "=" not in s:
        raise argparse.ArgumentTypeError("case must be label=path")
    name, path = s.split("=", 1)
    return name, path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--baseline", required=True)
    ap.add_argument("--label-baseline", default="baseline")
    ap.add_argument("--case", action="append", type=_case_arg, required=True)
    ap.add_argument("--window", type=int, default=512)
    ap.add_argument("--top-k", type=int, default=12)
    ap.add_argument("--compute-every", type=int, default=4)
    ap.add_argument("--default-fs", type=float, default=100.0)
    ap.add_argument("--analysis-seconds", type=float, default=10.0)
    ap.add_argument("--warmup-s", type=float, default=3.0)
    ap.add_argument("--max-rows", type=int, default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    report = evaluate_cases(
        args.baseline, args.case, window=args.window, top_k=args.top_k,
        compute_every=args.compute_every, default_fs=args.default_fs,
        analysis_seconds=args.analysis_seconds, warmup_s=args.warmup_s,
        max_rows=args.max_rows)
    report["baseline_label"] = args.label_baseline
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    for r in report["cases"]:
        print(f"  {r['case']}: {'PASS' if r['pass'] else 'FAIL'} "
              f"(baseline p95 {report['baseline']['p95']} < motion p25 {r['motion']['p25']}, "
              f"ratio {r['separation']['motion_median_over_empty_median']})",
              file=sys.stderr)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
