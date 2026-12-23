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

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluate_g2 import parse_ts  # noqa: E402


def load_samples(path):
    """Accepts {"ts", "bpm"} and receiver-vitals {"ts", "breathing_bpm"}."""
    samples = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            bpm = obj["bpm"] if "bpm" in obj else obj["breathing_bpm"]
            if isinstance(bpm, bool):
                raise ValueError("bpm is bool")
            samples.append((parse_ts(obj["ts"]), float(bpm)))
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"line {i}: malformed sample ({exc})") from exc
    samples.sort(key=lambda s: s[0])
    return samples


def evaluate(samples, segments, thresholds):
    limit = thresholds["g3_max_mae_bpm"]
    min_samples = thresholds.get("g3_min_samples", 60)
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
            seg_pass = len(vals) >= min_samples and mae <= limit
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
        "min_samples": min_samples,
        "segments": seg_results,
        "pass": bool(segments) and all_pass,
    }


def load_thresholds(config_path=None):
    from evaluate_g2 import load_thresholds as _shared

    return _shared(config_path, {"g3_max_mae_bpm": 2.0, "g3_min_samples": 60})


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--samples", required=True)
    ap.add_argument("--segments", required=True)
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--fs", type=float, default=None,
                    help="CSI sample rate (Hz); adds a Nyquist feasibility guard")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        thresholds = load_thresholds(args.config)
        report = evaluate(
            load_samples(args.samples),
            json.loads(Path(args.segments).read_text(encoding="utf-8")),
            thresholds,
        )
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.fs is not None:
        import nyquist  # same directory
        rep = nyquist.check(
            args.fs,
            safety=float(thresholds.get("nyquist_safety", nyquist.SAFETY)),
            breathing_band=thresholds.get("breathing_band_hz"),
            heart_band=thresholds.get("heart_band_hz"))
        report["nyquist"] = rep
        if not rep["breathing"]:
            report["pass"] = False
            report["nyquist_fail"] = (
                f"breathing band {rep['breathing_band_hz']} exceeds Nyquist "
                f"at fs={args.fs:g} Hz - the samples cannot support this claim")
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
