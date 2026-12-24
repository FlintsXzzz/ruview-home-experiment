#!/usr/bin/env python3
"""Benchmark Wraith's CSI motion metric on labelled public recordings.

Feeds two canonical CSI JSONL files (``empty`` and ``motion``/presence) through
``wraith.csi.CsiAnalyzer`` (production code) and reports motion-score
distributions. This is a dataset benchmark, not a live-room claim.

Typical use (Intel Wi-Fi CSI respiratory dataset, Zenodo 20122379, CC-BY-4.0)::

    python3 scripts/datasets.py --input CSI_complex1_..._20MHz_Empty.csv \
        --format csv --dataset intel-csi-respiratory \
        --real-prefix real- --imag-prefix imag- --ts-col timestamp --out empty.jsonl
    python3 scripts/datasets.py --input CSI_complex1_..._20MHz_OneSittingOneWalking.csv \
        --format csv --dataset intel-csi-respiratory \
        --real-prefix real- --imag-prefix imag- --ts-col timestamp --out walking.jsonl
    python3 scripts/benchmark_csi_presence.py --empty empty.jsonl --motion walking.jsonl

The motion metric is CsiAnalyzer.snapshot().motion (per-subcarrier RMS CV).
It is a heuristic; this script only reports whether the two labelled
recordings separate on that heuristic.
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.csi import CsiAnalyzer  # noqa: E402


def load_rows(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except ValueError as exc:
                raise ValueError(f"{path}:{i}: malformed JSON ({exc})") from exc
            if isinstance(obj, dict):
                rows.append(obj)
    if not rows:
        raise ValueError(f"no rows in {path}")
    return rows


def motion_series(rows, window=512, top_k=12, compute_every=4,
                  default_fs=20.0, analysis_seconds=10.0, warmup_s=2.0):
    an = CsiAnalyzer(window=window, top_k=top_k, compute_every=compute_every,
                     default_fs=default_fs, analysis_seconds=analysis_seconds)
    out = []
    for row in rows:
        snap = an.push(row)
        if not snap.active:
            continue
        ts = float(row.get("ts") or 0.0)
        if ts < warmup_s:
            continue
        out.append({
            "ts": ts,
            "motion": float(snap.motion),
            "breathing_bpm": float(snap.breathing_bpm),
            "breathing_conf": float(snap.breathing_conf),
            "fs": float(snap.fs),
            "subcarriers": int(snap.subcarriers),
        })
    if not out:
        raise ValueError("no active CSI snapshots produced (check format/fs)")
    return out


def summarize(series):
    motion = [s["motion"] for s in series]
    motion_sorted = sorted(motion)
    def pct(p):
        k = (len(motion_sorted) - 1) * p / 100.0
        lo = int(k)
        hi = min(lo + 1, len(motion_sorted) - 1)
        return motion_sorted[lo] + (motion_sorted[hi] - motion_sorted[lo]) * (k - lo)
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


def evaluate(empty_rows, motion_rows, **kw):
    empty = motion_series(empty_rows, **kw)
    motion = motion_series(motion_rows, **kw)
    e = summarize(empty)
    m = summarize(motion)
    # Conservative separation: empty upper tail should sit below motion center.
    separated = e["p95"] < m["p25"]
    ratio = round(m["median"] / e["median"], 3) if e["median"] > 1e-6 else None
    return {
        "gate": "G2-csi-dataset-benchmark",
        "tier": "benchmark",
        "note": "Public recorded CSI scored with Wraith's production CsiAnalyzer; "
                "not live-room evidence.",
        "empty": e,
        "motion": m,
        "separation": {
            "empty_p95_lt_motion_p25": separated,
            "motion_median_over_empty_median": ratio,
        },
        "pass": separated,
    }


def evaluate_many(baseline_rows, cases, **kw):
    """Evaluate baseline (empty) against one or more labeled motion cases.

    *cases* is an iterable of ``(name, rows)``. Returns a dict with per-case
    reports and an overall pass (all cases separated).
    """
    baseline = motion_series(baseline_rows, **kw)
    base = summarize(baseline)
    results = []
    for name, rows in cases:
        motion = summarize(motion_series(rows, **kw))
        separated = base["p95"] < motion["p25"]
        ratio = round(motion["median"] / base["median"], 3) if base["median"] > 1e-6 else None
        results.append({
            "case": name,
            "motion": motion,
            "separation": {
                "empty_p95_lt_motion_p25": separated,
                "motion_median_over_empty_median": ratio,
            },
            "pass": separated,
        })
    return {
        "gate": "G2-csi-dataset-benchmark",
        "tier": "benchmark",
        "note": "Public recorded CSI scored with Wraith's production CsiAnalyzer; "
                "not live-room evidence.",
        "empty": base,
        "cases": results,
        "pass": all(r["pass"] for r in results),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--empty", required=True, help="canonical CSI JSONL (empty/baseline)")
    ap.add_argument("--motion", action="append", required=True,
                    help="canonical CSI JSONL (motion/presence). Repeatable.")
    ap.add_argument("--label", action="append", default=None,
                    help="label for each --motion (repeat in same order)")
    ap.add_argument("--window", type=int, default=512)
    ap.add_argument("--top-k", type=int, default=12)
    ap.add_argument("--compute-every", type=int, default=4)
    ap.add_argument("--default-fs", type=float, default=20.0)
    ap.add_argument("--analysis-seconds", type=float, default=10.0)
    ap.add_argument("--warmup-s", type=float, default=2.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    labels = args.label or []
    if labels and len(labels) != len(args.motion):
        print("error: --label count must match --motion count", file=sys.stderr)
        return 2
    names = labels or [Path(p).stem for p in args.motion]
    try:
        if len(args.motion) == 1:
            report = evaluate(load_rows(args.empty), load_rows(args.motion[0]),
                              window=args.window, top_k=args.top_k,
                              compute_every=args.compute_every,
                              default_fs=args.default_fs,
                              analysis_seconds=args.analysis_seconds,
                              warmup_s=args.warmup_s)
            report["case"] = names[0]
        else:
            cases = [(name, load_rows(path)) for name, path in zip(names, args.motion)]
            report = evaluate_many(load_rows(args.empty), cases,
                                   window=args.window, top_k=args.top_k,
                                   compute_every=args.compute_every,
                                   default_fs=args.default_fs,
                                   analysis_seconds=args.analysis_seconds,
                                   warmup_s=args.warmup_s)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    if "cases" in report:
        for r in report["cases"]:
            print(f"  {r['case']}: {'PASS' if r['pass'] else 'FAIL'} "
                  f"(empty p95 {report['empty']['p95']} < motion p25 {r['motion']['p25']}, "
                  f"ratio {r['separation']['motion_median_over_empty_median']})",
                  file=sys.stderr)
    else:
        print(f"verdict: {'PASS' if report['pass'] else 'FAIL'} "
              f"(empty p95 {report['empty']['p95']} < motion p25 {report['motion']['p25']}, "
              f"median ratio {report['separation']['motion_median_over_empty_median']})",
              file=sys.stderr)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
