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

from evaluate_g2 import load_events  # noqa: E402


def episodes(events, end_ts=None, min_duration=0.0):
    if not events:
        return []
    end = float(end_ts) if end_ts is not None else events[-1][0]
    out = []
    for i, (ts, on) in enumerate(events):
        nxt = events[i + 1][0] if i + 1 < len(events) else end
        dur = nxt - ts
        if dur < min_duration:
            continue
        out.append(
            {
                "start": ts,
                "end": nxt,
                "duration_s": round(dur, 3),
                "state": "present" if on else "absent",
            }
        )
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--events", required=True)
    ap.add_argument("--min-duration", type=float, default=0.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    ev = load_events(args.events)
    end_ts = ev[-1][0] if ev else 0.0
    eps = episodes(ev, end_ts=end_ts, min_duration=args.min_duration)
    for e in eps:
        print(
            f"{e['start']:.0f}..{e['end']:.0f}  {e['state']:<8} {e['duration_s']:.0f}s"
        )
    if args.out:
        Path(args.out).write_text(json.dumps(eps, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
