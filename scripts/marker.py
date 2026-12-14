#!/usr/bin/env python3
"""Ground-truth trial marker: timestamp enter/exit on the aggregator clock.

Write trials BEFORE scoring (append-only), then cite the trials file
SHA-256 in your evidence-log entry — hand-picked windows after seeing
the data are how gates get gamed. Run this on the same host (and clock)
as csi_receiver.py; note NTP skew in evidence if clocks differ.

Usage:
  python3 scripts/marker.py trials.json enter
  python3 scripts/marker.py trials.json exit --kind stationary
  python3 scripts/marker.py trials.json exit --ts 1797206400
Prints the file SHA-256 after every append.
"""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def load_all(path):
    p = Path(path)
    if not p.exists():
        return []
    return json.loads(p.read_text(encoding="utf-8"))


def load_trials(path):
    """Complete enter/exit pairs only (orphan enters excluded)."""
    return [t for t in load_all(path) if "exit" in t]


def append_marker(path, label, ts=None, kind="walk"):
    if label not in ("enter", "exit"):
        raise ValueError(f"label must be enter|exit, got {label!r}")
    ts = time.time() if ts is None else float(ts)
    trials = load_all(path)
    if label == "enter":
        trials.append({"enter": ts, "kind": kind})
    else:
        pending = [t for t in trials if "exit" not in t]
        if not pending:
            raise ValueError("exit without a preceding enter")
        pending[-1]["exit"] = ts
    Path(path).write_text(json.dumps(trials, indent=2) + "\n", encoding="utf-8")
    return trials


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("trials", help="trials JSON file (created if absent)")
    ap.add_argument("label", choices=["enter", "exit"])
    ap.add_argument("--kind", default="walk", help="walk (default) or stationary")
    ap.add_argument(
        "--ts", type=float, default=None, help="epoch override (default: now)"
    )
    args = ap.parse_args(argv)
    try:
        append_marker(args.trials, args.label, ts=args.ts, kind=args.kind)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"sha256: {file_sha256(args.trials)}")
    print(f"complete trials: {len(load_trials(args.trials))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
