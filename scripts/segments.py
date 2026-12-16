#!/usr/bin/env python3
"""Pre-register metronome-paced breathing segments before capture.

Writes the segments JSON consumed by evaluate_g3.py
([{"start": <epoch>, "end": <epoch>, "target_bpm": <float>}]) for a
targets x secs plan anchored at start_ts. Segments must be written
BEFORE capture: hand-picked windows after seeing the data are how
gates get gamed (see scripts/marker.py).

Usage:
  python3 scripts/segments.py --out segments.json
  python3 scripts/segments.py --targets 12,18 --secs 180 \
      --start 1797206400 --out segments.json
  python3 scripts/segments.py --validate segments.json
  python3 scripts/segments.py --cues --start 1797206400
"""

import argparse
import json
import math
import sys
import time
from pathlib import Path


def plan_segments(targets, secs, start_ts):
    """Contiguous, non-overlapping segments: one per bpm target."""
    start = float(start_ts)
    step = float(secs)
    segments = []
    for i, bpm in enumerate(targets):
        seg_start = start + i * step
        segments.append(
            {"start": seg_start, "end": seg_start + step, "target_bpm": float(bpm)}
        )
    return segments


def validate_segments(segments, thresholds):
    """Return (ok, problems) for a pre-registered segment plan."""
    problems = []
    min_secs = float(thresholds.get("g3_min_samples", 60))
    if len(segments) < 2:
        problems.append(f"need at least 2 segments, got {len(segments)}")
    seen_targets = set()
    prev_start = prev_end = None
    for i, seg in enumerate(segments):
        try:
            start = float(seg["start"])
            end = float(seg["end"])
            target = float(seg["target_bpm"])
        except (KeyError, TypeError, ValueError):
            problems.append(f"segment {i}: needs numeric start, end, target_bpm")
            continue
        if not all(math.isfinite(v) for v in (start, end, target)):
            problems.append(f"segment {i}: non-finite number in start/end/target_bpm")
            continue
        if target <= 0:
            problems.append(f"segment {i}: target_bpm must be > 0, got {target:g}")
        if target in seen_targets:
            problems.append(f"segment {i}: duplicate target_bpm {target:g}")
        seen_targets.add(target)
        if end <= start:
            problems.append(
                f"segment {i}: end must be after start ({start:g} >= {end:g})"
            )
        elif end - start < min_secs:
            problems.append(
                f"segment {i}: {end - start:g}s is shorter than the "
                f"{min_secs:g}s minimum (g3_min_samples at 1 sample/s)"
            )
        if prev_start is not None and start < prev_start:
            problems.append(
                f"segment {i}: out of order (starts {start:g} before {prev_start:g})"
            )
        if prev_end is not None and start < prev_end:
            problems.append(
                f"segment {i}: overlaps previous segment "
                f"(starts {start:g} < {prev_end:g})"
            )
        prev_start, prev_end = start, end
    return (not problems, problems)


def load_thresholds(config_path="config/gates.json"):
    """Start from the G3 minimum, overlay config keys when the file exists."""
    thresholds = {"g3_min_samples": 60}
    path = Path(config_path)
    if path.exists():
        thresholds.update(json.loads(path.read_text(encoding="utf-8")))
    return thresholds


def _parse_targets(text):
    return [float(part) for part in text.split(",") if part.strip()]


def _parse_start(text):
    return time.time() if text == "now" else float(text)


def _fmt_duration(secs):
    total = int(round(secs))
    return f"{total // 60}m {total % 60}s"


def _fmt_local(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def cue_lines(segments):
    """Human-readable schedule derived from the planned segments."""
    lines = [
        f"start {_fmt_local(seg['start'])} \u2014 breathe "
        f"{seg['target_bpm']:g}/min for {_fmt_duration(seg['end'] - seg['start'])}"
        for seg in segments
    ]
    total = sum(seg["end"] - seg["start"] for seg in segments)
    lines.append(f"total {_fmt_duration(total)} across {len(segments)} segments")
    lines.append("press enter-free: no interaction needed")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--out", metavar="PATH", help="write the planned segments JSON")
    mode.add_argument(
        "--validate", metavar="PATH", help="validate an existing segments file"
    )
    mode.add_argument("--cues", action="store_true", help="print the cue schedule")
    ap.add_argument("--targets", default="12,18", help="comma-separated bpm targets")
    ap.add_argument("--secs", type=float, default=180.0, help="seconds per segment")
    ap.add_argument("--start", default="now", help="epoch anchor or 'now'")
    ap.add_argument(
        "--config", default="config/gates.json", help="thresholds for --validate"
    )
    args = ap.parse_args(argv)

    try:
        if args.validate:
            segments = json.loads(Path(args.validate).read_text(encoding="utf-8"))
            ok, problems = validate_segments(segments, load_thresholds(args.config))
            for problem in problems:
                print(f"problem: {problem}", file=sys.stderr)
            if not ok:
                return 2
            print(f"ok: {len(segments)} segments valid")
            return 0
        segments = plan_segments(
            _parse_targets(args.targets), args.secs, _parse_start(args.start)
        )
        if args.out:
            Path(args.out).write_text(
                json.dumps(segments, indent=2) + "\n", encoding="utf-8"
            )
            total = sum(seg["end"] - seg["start"] for seg in segments)
            print(
                f"wrote {len(segments)} segments to {args.out} ({_fmt_duration(total)})"
            )
            return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for line in cue_lines(segments):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
