#!/usr/bin/env python3
"""Evaluate gate G3 (paced breathing) for RuView.

Sample input: JSONL {"ts": <epoch|ISO8601>, "bpm": <float>}
Segments input: JSON list [{"start": <ts>, "end": <ts>, "target_bpm": <float>}]
  (e.g. metronome-paced breathing at 12/min and 18/min, 3 min each)

Threshold (config/gates.json, PLAN.md G3): per-segment MAE <= g3_max_mae_bpm
(default 2.0). A segment with no samples fails (mae=null) — never silently pass.

Usage:
  python3 scripts/evaluate_g3.py --samples samples.jsonl \
      --segments segments.json [--config config/gates.json] [--out g3-result.json]
"""

import argparse
import json
import sys
from pathlib import Path

from evaluate_g2 import parse_ts


def load_samples(path):
    samples = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            samples.append((parse_ts(obj["ts"]), float(obj["bpm"])))
    samples.sort(key=lambda s: s[0])
    return samples


def evaluate(samples, segments, thresholds):
    limit = thresholds["g3_max_mae_bpm"]
    seg_results = []
    all_pass = True
    for seg in segments:
        start, end, target = (
            parse_ts(seg["start"]),
            parse_ts(seg["end"]),
            float(seg["target_bpm"]),
        )
        vals = [bpm for ts, bpm in samples if start <= ts <= end]
        if vals:
            mae = sum(abs(v - target) for v in vals) / len(vals)
            seg_pass = mae <= limit
        else:
            mae, seg_pass = None, False
        all_pass = all_pass and seg_pass
        seg_results.append(
            {
                "start": start,
                "end": end,
                "target_bpm": target,
                "n": len(vals),
                "mae": (round(mae, 3) if mae is not None else None),
                "pass": seg_pass,
            }
        )
    return {
        "gate": "G3",
        "max_mae_bpm": limit,
        "segments": seg_results,
        "pass": bool(all_pass),
    }


def load_thresholds(config_path):
    defaults = {"g3_max_mae_bpm": 2.0}
    if config_path and Path(config_path).exists():
        defaults.update(json.loads(Path(config_path).read_text(encoding="utf-8")))
    return defaults


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--samples", required=True)
    ap.add_argument("--segments", required=True)
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    report = evaluate(
        load_samples(args.samples),
        json.loads(Path(args.segments).read_text(encoding="utf-8")),
        load_thresholds(args.config),
    )
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
