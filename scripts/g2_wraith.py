#!/usr/bin/env python3
"""Score the G2 gate for a Wraith run: sensing timeline + pre-registered trials.

Wraith logs room state to SQLite (default ``wraith.db``) or emits JSONL with
``--headless --json``. This joins that timeline with marker trials recorded
*before* scoring (``scripts/marker.py``) and reuses ``evaluate_g2.evaluate``, so
the Wraith arm and the CSI arm are scored by exactly the same code.

Protocol (record the trials first, then score - never hand-pick windows):

    # terminal 1 - sensing with the log on
    python3 -m wraith --calibrate 20

    # terminal 2 - ground truth (repeat 10x: walk in, stay ~10 s, walk out)
    python3 scripts/marker.py trials.json enter
    python3 scripts/marker.py trials.json exit

    # score: first 10 empty minutes + the 10 walk-ins
    python3 scripts/g2_wraith.py --db wraith.db --trials trials.json

``present`` means state != EMPTY: STILL counts as present, because a seated
body is occupancy and the empty-room half must not be flattered.

Usage:
  python3 scripts/g2_wraith.py --db wraith.db --trials trials.json
  python3 scripts/g2_wraith.py --jsonl run.jsonl --empty 1798046400,1798047000
  python3 scripts/g2_wraith.py --db wraith.db --trials trials.json --out g2.json
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evaluate_g2  # noqa: E402
import marker  # noqa: E402

#: States that count as "present" (anything but EMPTY).
PRESENT_STATES = {"STILL", "MOTION", "ACTIVE"}


def samples_from_db(path):
    """[(ts, state)] from a Wraith SQLite log, opened read-only."""
    uri = "file:" + Path(path).resolve().as_posix() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        rows = conn.execute("SELECT ts, state FROM samples ORDER BY ts").fetchall()
    finally:
        conn.close()
    return [(float(ts), str(state)) for ts, state in rows]


def samples_from_jsonl(path):
    """[(ts, state)] from ``python -m wraith --headless --json`` output."""
    out = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            out.append((float(obj["ts"]), str(obj.get("state") or "EMPTY")))
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"line {i}: malformed sample ({exc})") from exc
    out.sort(key=lambda s: s[0])
    return out


def events_from_samples(samples, exclude_first=0.0):
    """[(ts, present)] for the evaluator; optionally drop the first seconds."""
    if not samples:
        return []
    cutoff = samples[0][0] + max(0.0, float(exclude_first))
    kept = [(ts, st) for ts, st in samples if ts >= cutoff]
    return [(ts, st.upper() in PRESENT_STATES) for ts, st in kept]


def auto_empty_window(events, trials, seconds=600.0):
    """The window ending at the first walk-in enter, clamped to known data."""
    enters = [evaluate_g2.parse_ts(t["enter"]) for t in trials if "enter" in t]
    if not enters or not events:
        return None
    end = min(enters)
    start = end - max(1.0, float(seconds))
    if events[0][0] > start:
        start = events[0][0]  # never claim an uncovered window
    return (start, end) if end > start else None


def score(events, empty_window, trials, thresholds):
    """Run the shared evaluator and attach what made this arm different."""
    result = evaluate_g2.evaluate(events, empty_window, trials, thresholds)
    result["gate"] = "G2-wraith"
    result["detector"] = "Wraith RSSI heuristic (motion-based; STILL = present)"
    result["samples"] = len(events)
    result["empty_window"] = list(empty_window)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--db", help="Wraith SQLite log")
    src.add_argument("--jsonl", help="Wraith --headless --json output")
    ap.add_argument("--trials", default=None, help="marker trials JSON")
    ap.add_argument("--empty", default=None, help="START,END empty-room window")
    ap.add_argument("--empty-seconds", type=float, default=600.0,
                    help="auto window length before the first walk-in")
    ap.add_argument("--exclude-first", type=float, default=0.0,
                    help="drop the first N seconds (calibration warm-up)")
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        samples = (samples_from_db(args.db) if args.db
                   else samples_from_jsonl(args.jsonl))
        if not samples:
            raise ValueError("no samples in the source")
        events = events_from_samples(samples, args.exclude_first)
        trials = marker.load_trials(args.trials) if args.trials else []
        if args.empty:
            start_s, end_s = args.empty.split(",", 1)
            empty = (evaluate_g2.parse_ts(start_s), evaluate_g2.parse_ts(end_s))
        else:
            empty = auto_empty_window(events, trials, args.empty_seconds)
            if empty is None:
                raise ValueError(
                    "no empty window: pass --empty START,END or record trials")
        thresholds = evaluate_g2.load_thresholds(args.config)
        report = score(events, empty, trials, thresholds)
    except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"verdict: {'PASS' if report['pass'] else 'FAIL'} "
          f"(empty {report['empty_present_pct']}% <= "
          f"{thresholds['g2_empty_max_present_pct']}%, "
          f"hit rate {report['hit_rate']} >= {thresholds['g2_min_hit_rate']})",
          file=sys.stderr)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
