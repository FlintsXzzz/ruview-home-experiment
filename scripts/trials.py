#!/usr/bin/env python3
"""Generate and validate G2 trial / perturbation window files.

WHY: the "walk in/out x10" protocol is hand-typed today, and a typo in a
trial window invalidates a whole G2 run. This script emits the canonical
walk10 and stationary protocols from one start epoch, validates an
existing trials file, and writes the fan/microwave perturbation windows.

IMPORTANT: evaluate_g2.evaluate treats every trial whose `kind` is not
"stationary" as a walk trial, and its CLI accepts only ONE perturbation
window (`--perturb START,END`). Perturb windows must therefore never be
written into trials.json: they belong in their own file (--perturb-out)
and are passed one at a time.

Usage:
  python3 scripts/trials.py --out trials.json --protocol walk10 --start now
  python3 scripts/trials.py --check trials.json --protocol walk10
  python3 scripts/trials.py --perturb-out perturb.json --start 1797206400
"""

import argparse
import json
import sys
import time
from pathlib import Path

PROTOCOLS = {"walk10": 10, "stationary": 1}
STATIONARY_S = 300.0
PERTURB_S = 300.0


def generate(protocol, start_ts, in_s=60.0, gap_s=60.0) -> list:
    """Canonical trials for a protocol.

    walk10: 10 walk trials, `in_s` seconds inside and `gap_s` seconds
    between them. stationary: one 300 s stationary trial.
    """
    start = float(start_ts)
    if protocol == "walk10":
        stride = float(in_s) + float(gap_s)
        return [
            {
                "enter": start + i * stride,
                "exit": start + i * stride + float(in_s),
                "kind": "walk",
            }
            for i in range(10)
        ]
    if protocol == "stationary":
        return [{"enter": start, "exit": start + STATIONARY_S, "kind": "stationary"}]
    raise ValueError(
        f"unknown protocol {protocol!r} (expected one of {sorted(PROTOCOLS)})"
    )


def perturb_windows(start_ts) -> list:
    """Fan then microwave windows, 300 s each, non-overlapping."""
    start = float(start_ts)
    return [
        {"start": start, "end": start + PERTURB_S, "label": "fan"},
        {
            "start": start + PERTURB_S,
            "end": start + 2 * PERTURB_S,
            "label": "microwave",
        },
    ]


def check(trials, protocol) -> tuple:
    """Validate a trials list against a protocol. Returns (ok, errors)."""
    if protocol not in PROTOCOLS:
        raise ValueError(
            f"unknown protocol {protocol!r} (expected one of {sorted(PROTOCOLS)})"
        )
    if not isinstance(trials, list):
        return False, ["trials must be a JSON list"]
    errors = []
    expected = PROTOCOLS[protocol]
    if len(trials) != expected:
        errors.append(f"expected {expected} trials for {protocol}, got {len(trials)}")
    spans = []
    for i, trial in enumerate(trials):
        if not isinstance(trial, dict) or "enter" not in trial or "exit" not in trial:
            errors.append(f"trial {i}: incomplete pair (needs enter and exit)")
            continue
        try:
            enter, exit_ = float(trial["enter"]), float(trial["exit"])
        except (TypeError, ValueError):
            errors.append(f"trial {i}: enter/exit must be numeric")
            continue
        if exit_ <= enter:
            errors.append(f"trial {i}: exit {exit_} must be after enter {enter}")
            continue
        spans.append((enter, exit_, i))
    spans.sort()
    for (a_start, a_end, a_idx), (b_start, b_end, b_idx) in zip(spans, spans[1:]):
        if b_start < a_end:
            errors.append(
                f"trial {b_idx} overlaps trial {a_idx}: "
                f"[{b_start}, {b_end}] starts before {a_end}"
            )
    return (not errors, errors)


def _parse_start(value) -> float:
    if str(value).strip().lower() == "now":
        return time.time()
    return float(value)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=None, help="write generated trials JSON here")
    ap.add_argument(
        "--protocol", choices=sorted(PROTOCOLS), default="walk10", help="trial protocol"
    )
    ap.add_argument("--start", default="now", help="now or epoch seconds")
    ap.add_argument(
        "--check", default=None, metavar="FILE", help="validate an existing trials file"
    )
    ap.add_argument(
        "--perturb-out",
        default=None,
        metavar="PATH",
        help="write fan/microwave perturbation windows here",
    )
    args = ap.parse_args(argv)

    try:
        if args.check:
            trials = json.loads(Path(args.check).read_text(encoding="utf-8"))
            ok, errors = check(trials, args.protocol)
            if ok:
                print(f"{args.check}: OK ({len(trials)} {args.protocol} trials)")
                return 0
            for error in errors:
                print(f"error: {error}", file=sys.stderr)
            return 2
        start = _parse_start(args.start)
        if args.perturb_out:
            windows = perturb_windows(start)
            Path(args.perturb_out).write_text(
                json.dumps(windows, indent=2) + "\n", encoding="utf-8"
            )
            fan = windows[0]
            print(f"wrote {len(windows)} perturb windows to {args.perturb_out}")
            print("run ONE window at a time (evaluate_g2 accepts a single --perturb):")
            print(f"  --perturb {fan['start']:.0f},{fan['end']:.0f}   # fan")
            return 0
        if not args.out:
            print(
                "error: nothing to do: pass --out, --check or --perturb-out",
                file=sys.stderr,
            )
            return 2
        trials = generate(args.protocol, start)
        Path(args.out).write_text(json.dumps(trials, indent=2) + "\n", encoding="utf-8")
        ok, _ = check(trials, args.protocol)
        print(
            f"wrote {len(trials)} {args.protocol} trials to {args.out} "
            f"(check: {'OK' if ok else 'FAIL'})"
        )
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
