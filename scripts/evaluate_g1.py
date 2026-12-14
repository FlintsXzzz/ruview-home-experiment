#!/usr/bin/env python3
"""Evaluate gate G1 (CSI yield) from receiver stats logs.

The receiver prints a stats line every 10 s:
  stats: 19.8 fps, frames=198 bad=0 other=3

G1 passes when at least --min-windows samples (default 6 ≈ 60 s of
stats) exist AND the minimum observed fps >= g1_min_hz (config/gates.json,
default 15). A single deep dip fails the gate — stalls are the failure
mode being tested, so the minimum, not the mean, decides. The mean is
reported for context.

Usage:
  python3 scripts/evaluate_g1.py --log receiver.log \
      [--config config/gates.json] [--min-windows 6] [--out g1-result.json]
"""

import argparse
import json
import re
import sys
from pathlib import Path

STATS_RE = re.compile(r"stats:\s*([0-9]+(?:\.[0-9]+)?)\s*fps")


def parse_stats(text):
    """Extract fps values from receiver text stats and/or JSONL stats."""
    values = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
            except ValueError:
                continue
            if isinstance(obj, dict) and "fps" in obj:
                try:
                    if not isinstance(obj["fps"], bool):
                        values.append(float(obj["fps"]))
                except (TypeError, ValueError):
                    pass
                continue
        values.extend(float(m) for m in STATS_RE.findall(line))
    return values


def evaluate(fps_values, thresholds, min_windows=60):
    limit = thresholds["g1_min_hz"]
    if not fps_values:
        return {
            "gate": "G1",
            "n_windows": 0,
            "min_fps": None,
            "mean_fps": None,
            "min_hz_required": limit,
            "pass": False,
        }
    result = {
        "gate": "G1",
        "n_windows": len(fps_values),
        "min_fps": min(fps_values),
        "mean_fps": round(sum(fps_values) / len(fps_values), 2),
        "min_hz_required": limit,
        "pass": len(fps_values) >= min_windows and min(fps_values) >= limit,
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
        "--min-windows",
        type=int,
        default=60,
        help="stats windows required (10 s cadence: 60 = 10 min sustained)",
    )
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    report = evaluate(
        parse_stats(Path(args.log).read_text(encoding="utf-8")),
        load_thresholds(args.config),
        args.min_windows,
    )
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
