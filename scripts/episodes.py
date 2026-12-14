#!/usr/bin/env python3
"""Summarize presence events into episodes (start/end/duration per state).

Eyeball tool for gate runs: turns an events JSONL (receiver or
mqtt_to_jsonl output) into a human timeline before formal G2 scoring,
and can drop sub-second flicker with --min-duration.

Usage:
  python3 scripts/episodes.py --events events.jsonl [--min-duration 5] [--out episodes.json]
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from evaluate_g2 import load_events, parse_ts  # noqa: E402


def episodes(events, end_ts=None, min_duration=0.0):
    """Segment a state timeline. With end_ts=None the final episode is
    open-ended (end/duration None, open_ended=True) and exempt from
    min_duration filtering — its true length is unknown, not zero."""
    if not events:
        return []
    out = []
    for i, (ts, on) in enumerate(events):
        state = "present" if on else "absent"
        if i == len(events) - 1 and end_ts is None:
            out.append(
                {
                    "start": ts,
                    "end": None,
                    "duration_s": None,
                    "state": state,
                    "open_ended": True,
                }
            )
            continue
        nxt = events[i + 1][0] if i + 1 < len(events) else float(end_ts)
        dur = nxt - ts
        if dur < min_duration:
            continue
        out.append(
            {
                "start": ts,
                "end": nxt,
                "duration_s": round(dur, 3),
                "state": state,
            }
        )
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--events", required=True)
    ap.add_argument("--min-duration", type=float, default=0.0)
    ap.add_argument(
        "--end-ts",
        default=None,
        help="observation end (epoch/ISO); default: final episode open-ended",
    )
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        ev = load_events(args.events)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    end_ts = parse_ts(args.end_ts) if args.end_ts else None
    eps = episodes(ev, end_ts=end_ts, min_duration=args.min_duration)
    for e in eps:
        if e["end"] is None:
            print(f"{e['start']:.0f}..open-ended  {e['state']:<8} ?s")
        else:
            print(
                f"{e['start']:.0f}..{e['end']:.0f}  {e['state']:<8} {e['duration_s']:.0f}s"
            )
    if args.out:
        Path(args.out).write_text(json.dumps(eps, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
