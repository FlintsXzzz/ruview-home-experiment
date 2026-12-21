#!/usr/bin/env python3
"""Capture and compare empty-room baselines for the presence heuristic.

A baseline is the learned ambient metric (mean + k*std of the per-frame mean
absolute amplitude delta) for one room. PresenceHeuristic calibrates once
per run and then forgets; this script makes the baseline a first-class
object so per-room drift across days becomes visible instead of silent.

A baseline is only valid for the room and node count it was captured with,
and a drifted baseline means G2's empty-room % is no longer comparable to
earlier runs.

Usage:
  python3 scripts/baseline.py capture --frames empty.jsonl --empty 0,600 \
      --room living-room --out base.json
  python3 scripts/baseline.py compare base-mon.json base-tue.json \
      --config config/gates.json
  python3 scripts/baseline.py compare base-mon.json base-tue.json \
      --drift-max-pct 25
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evaluate_g2


def _metric_series(rows):
    """Per-frame mean absolute amplitude deltas over the given rows.

    Mirrors PresenceHeuristic.feed exactly (per node: one-frame history,
    skip empty frames, skip length changes, skip seq jumps) so the numbers
    are comparable to what the receiver learns during calibration.
    """
    prev = {}
    prev_seq = {}
    series = []
    for row in rows:
        amps = row.get("amplitudes") or []
        if not amps:
            continue
        nid = row.get("node_id", 0)
        seq = row.get("seq")
        if seq is not None and nid in prev_seq:
            expected = (prev_seq[nid] + 1) & 0xFFFFFFFF
            if seq != expected:
                prev[nid] = list(amps)
                prev_seq[nid] = seq
                continue
        if seq is not None:
            prev_seq[nid] = seq
        if nid in prev:
            if len(amps) != len(prev[nid]):
                prev[nid] = list(amps)
                continue
            series.append(sum(abs(a - p) for a, p in zip(amps, prev[nid])) / len(amps))
        prev[nid] = list(amps)
    return series


def compute_baseline(rows, window, k=3.0, room="unknown"):
    """Baseline object for one empty-room window.

    Rows are selected by ts inside [start, end] (inclusive), then reduced to
    the same amplitude-delta metric PresenceHeuristic learns from, with
    threshold = metric_mean + k*metric_std. `ts` is the window end (the
    instant the baseline represents), so results are reproducible without a
    wall clock. With no comparable samples (n == 0) the statistics are None.
    """
    start, end = window
    in_window = []
    for row in rows:
        ts = evaluate_g2.parse_ts(row["ts"])
        if start <= ts <= end:
            in_window.append(row)
    series = _metric_series(in_window)
    n = len(series)
    node_count = len({row.get("node_id", 0) for row in in_window})
    if n:
        mean = sum(series) / n
        std = math.sqrt(sum((v - mean) ** 2 for v in series) / n)
        threshold = mean + k * std
    else:
        mean = std = threshold = None
    return {
        "room": room,
        "ts": float(end),
        "node_count": node_count,
        "metric_mean": mean,
        "metric_std": std,
        "threshold": threshold,
        "k": float(k),
        "n": n,
    }


def compare_baselines(a, b, drift_max_pct):
    """Drift between two baselines, gated at drift_max_pct.

    drift_pct = abs(b - a) / a * 100. A zero (or missing) threshold_a makes
    the ratio undefined: drift_pct None and verdict "incomparable". Exactly
    at the limit is "stable"; only strictly above it is "drifted".
    """
    threshold_a = a.get("threshold")
    threshold_b = b.get("threshold")
    if not threshold_a or threshold_b is None:
        return {
            "threshold_a": threshold_a,
            "threshold_b": threshold_b,
            "drift_pct": None,
            "verdict": "incomparable",
            "drift_max_pct": float(drift_max_pct),
        }
    drift_pct = abs(threshold_b - threshold_a) / threshold_a * 100.0
    return {
        "threshold_a": threshold_a,
        "threshold_b": threshold_b,
        "drift_pct": drift_pct,
        "verdict": "stable" if drift_pct <= drift_max_pct else "drifted",
        "drift_max_pct": float(drift_max_pct),
    }


def _load_rows(path):
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _parse_window(value):
    start_s, end_s = value.split(",", 1)
    return (evaluate_g2.parse_ts(start_s), evaluate_g2.parse_ts(end_s))


def _cmd_capture(args):
    try:
        rows = _load_rows(args.frames)
        window = _parse_window(args.empty)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    base = compute_baseline(rows, window, k=args.k, room=args.room)
    if not base["n"]:
        print(
            "error: no frames with comparable amplitudes inside the window",
            file=sys.stderr,
        )
        return 2
    text = json.dumps(base, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


def _cmd_compare(args):
    try:
        a = json.loads(Path(args.a).read_text(encoding="utf-8"))
        b = json.loads(Path(args.b).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    drift_max = args.drift_max_pct
    if drift_max is None:
        drift_max = evaluate_g2.load_thresholds(args.config, defaults={}).get(
            "baseline_drift_max_pct", 25.0
        )
    res = compare_baselines(a, b, drift_max)
    print(f"threshold_a: {res['threshold_a']}")
    print(f"threshold_b: {res['threshold_b']}")
    drift = "-" if res["drift_pct"] is None else f"{res['drift_pct']:.3f}%"
    print(f"drift: {drift} (max {res['drift_max_pct']}%)")
    print(f"verdict: {res['verdict']}")
    if res["verdict"] == "stable":
        return 0
    if res["verdict"] == "drifted":
        return 1
    return 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    capture = sub.add_parser(
        "capture", help="capture a baseline from empty-room frames"
    )
    capture.add_argument(
        "--frames", required=True, help="JSONL rows {ts,node_id,amplitudes,...}"
    )
    capture.add_argument(
        "--empty", required=True, help="START,END window of empty-room rows"
    )
    capture.add_argument(
        "--room", required=True, help="room name this baseline belongs to"
    )
    capture.add_argument("--out", required=True, help="baseline JSON output path")
    capture.add_argument(
        "--k", type=float, default=3.0, help="std multiplier (default 3.0)"
    )
    capture.set_defaults(func=_cmd_capture)

    compare = sub.add_parser("compare", help="compare two baselines for drift")
    compare.add_argument("a", help="earlier baseline JSON")
    compare.add_argument("b", help="later baseline JSON")
    compare.add_argument(
        "--drift-max-pct",
        type=float,
        default=None,
        help="drift gate (default: config baseline_drift_max_pct, else 25)",
    )
    compare.add_argument("--config", default="config/gates.json")
    compare.set_defaults(func=_cmd_compare)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
