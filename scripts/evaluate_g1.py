#!/usr/bin/env python3
"""Evaluate gate G1 (CSI yield) from receiver stats logs.

The receiver prints a stats line every 10 s:
  stats: 19.8 fps, frames=198 bad=0 other=3

G1 passes when at least --min-windows samples (default 60 ≈ 10 min of
stats at the receiver's 10 s cadence) exist AND the minimum observed
fps >= g1_min_hz (config/gates.json, default 15). A single deep dip
fails the gate — stalls are the failure mode being tested, so the
minimum, not the mean, decides. Timestamp gaps >25 s (JSONL stats
only) also fail. The mean is reported for context. Use --node to score
one node's fps from --stats-out records instead of the aggregate.

Usage:
  python3 scripts/evaluate_g1.py --log stats.jsonl \
      [--config config/gates.json] [--min-windows 60] [--node 1] [--out g1-result.json]
"""

import argparse
import json
import re
import sys
from pathlib import Path

STATS_RE = re.compile(r"stats:\s*([0-9]+(?:\.[0-9]+)?)\s*fps")


def parse_stats_records(text):
    """Parse receiver stats (text or JSONL) into records:
    {"ts": float|None, "fps": float, "nodes": dict|None}."""
    records = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
            except ValueError:
                continue
            if isinstance(obj, dict) and "fps" in obj:
                try:
                    if isinstance(obj["fps"], bool):
                        continue
                    fps = float(obj["fps"])
                except (TypeError, ValueError):
                    continue
                ts = obj.get("ts")
                records.append(
                    {
                        "ts": (
                            float(ts)
                            if isinstance(ts, (int, float)) and not isinstance(ts, bool)
                            else None
                        ),
                        "fps": fps,
                        "nodes": obj.get("nodes")
                        if isinstance(obj.get("nodes"), dict)
                        else None,
                    }
                )
                continue
        for m in STATS_RE.findall(line):
            records.append({"ts": None, "fps": float(m), "nodes": None})
    return records


def parse_stats(text):
    """Extract fps values from receiver text stats and/or JSONL stats."""
    return [r["fps"] for r in parse_stats_records(text)]


def evaluate(fps_values, thresholds, min_windows=60, timestamps=None):
    limit = thresholds["g1_min_hz"]
    max_gap = None
    gap_failed = False
    if (
        timestamps
        and len(timestamps) == len(fps_values)
        and all(t is not None for t in timestamps)
    ):
        ordered = sorted(float(t) for t in timestamps)
        diffs = [b - a for a, b in zip(ordered, ordered[1:])]
        max_gap = round(max(diffs), 3) if diffs else 0.0
        gap_failed = max_gap > 25.0  # >2.5x the 10 s stats cadence = stall
    if not fps_values:
        return {
            "gate": "G1",
            "n_windows": 0,
            "min_fps": None,
            "mean_fps": None,
            "max_gap_s": max_gap,
            "gap_detected": gap_failed,
            "min_hz_required": limit,
            "pass": False,
        }
    result = {
        "gate": "G1",
        "n_windows": len(fps_values),
        "min_fps": min(fps_values),
        "mean_fps": round(sum(fps_values) / len(fps_values), 2),
        "max_gap_s": max_gap,
        "gap_detected": gap_failed,
        "min_hz_required": limit,
        "pass": len(fps_values) >= min_windows
        and min(fps_values) >= limit
        and not gap_failed,
    }
    return result


def load_thresholds(config_path=None):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from evaluate_g2 import load_thresholds as _shared

    return _shared(config_path, {"g1_min_hz": 15})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--log", required=True, help="receiver stderr/log file with stats lines"
    )
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument(
        "--node",
        default=None,
        help="score only this node's fps from JSONL stats records",
    )
    ap.add_argument(
        "--min-windows",
        type=int,
        default=60,
        help="stats windows required (10 s cadence: 60 = 10 min sustained)",
    )
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        records = parse_stats_records(Path(args.log).read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.node is not None:
        records = [
            {"ts": r["ts"], "fps": float(r["nodes"][args.node]), "nodes": None}
            for r in records
            if r.get("nodes") and args.node in r["nodes"]
        ]
    timestamps = [r["ts"] for r in records]
    report = evaluate(
        [r["fps"] for r in records],
        load_thresholds(args.config),
        args.min_windows,
        timestamps=timestamps if all(t is not None for t in timestamps) else None,
    )
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
