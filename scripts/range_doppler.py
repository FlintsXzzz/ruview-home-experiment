#!/usr/bin/env python3
"""Range-Doppler analysis of genuine complex CSI (offline, stdlib only).

Consume the canonical JSONL produced by ``scripts/datasets.py`` (it must have
``amplitudes``, ``phases`` and ``ts``) and report sliding-window
``motion_ratio`` values from ``wraith.range_doppler``. With ``--labels``
(the dataset's ground-truth CSV with ``Label,Start Time,End Time`` in epoch
ms), also reports median score per label.

Example (monostatic COTS-laptop dataset)::

    python3 scripts/datasets.py --input walking_HP/csi.csv --format csv \\
        --dataset monostatic-laptop --real-prefix csi1- --imag-prefix csi1- \\
        --ts-col unix_timestamp --out frames.jsonl
    python3 scripts/range_doppler.py --input frames.jsonl --fs 100 \\
        --bandwidth 160e6 --bg-from 5 --bg-to 25 --labels labels.csv

``motion_ratio`` is a relative, uncalibrated cue - not a presence gate.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.range_doppler import (  # noqa: E402
    background_reference, complex_frame, window_scores,
)


def load_frames(path):
    frames = []
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            if "phases" not in row:
                raise ValueError(f"line {i}: no phases (range-Doppler needs I/Q)")
            frames.append((float(row["ts"]), complex_frame(row["amplitudes"],
                                                           row["phases"])))
    return frames


def load_labels(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["Label"], float(r["Start Time"]) / 1000.0,
                 float(r["End Time"]) / 1000.0) for r in csv.DictReader(f)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", required=True, help="canonical CSI JSONL")
    ap.add_argument("--fs", type=float, required=True,
                    help="packet rate in Hz (from the dataset docs)")
    ap.add_argument("--bandwidth", type=float, default=160e6,
                    help="CSI bandwidth in Hz (default: 160 MHz)")
    ap.add_argument("--window", type=int, default=64)
    ap.add_argument("--hop", type=int, default=32)
    ap.add_argument("--bg-from", type=float, default=None,
                    help="quiet reference window start (s from first frame)")
    ap.add_argument("--bg-to", type=float, default=None,
                    help="quiet reference window end (s from first frame)")
    ap.add_argument("--labels", default=None,
                    help="ground-truth CSV (Label,Start Time,End Time in ms)")
    ap.add_argument("--out", default=None, help="write window scores as JSONL")
    args = ap.parse_args(argv)

    try:
        frames = load_frames(args.input)
        if len(frames) < args.window + 1:
            raise ValueError("not enough frames for one window")
        t0 = frames[0][0]
        lo = args.bg_from if args.bg_from is not None else 0.0
        hi = args.bg_to if args.bg_to is not None else (
            frames[min(args.window * 2, len(frames) - 1)][0] - t0)
        bg_frames = [h for ts, h in frames if lo <= ts - t0 <= hi]
        if len(bg_frames) < 4:
            raise ValueError("background reference has fewer than 4 frames")
        background = background_reference(bg_frames)
        scores = []
        for start, sc in window_scores([h for _, h in frames], background,
                                       args.fs, args.bandwidth,
                                       window=args.window, hop=args.hop):
            scores.append({"t": frames[start][0] - t0, **sc})
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.out:
        Path(args.out).write_text(
            "".join(json.dumps(s, sort_keys=True) + "\n" for s in scores),
            encoding="utf-8")
        print(f"wrote {len(scores)} windows to {args.out}", file=sys.stderr)
    else:
        for s in scores[:10]:
            print(f"t={s['t']:7.2f}s  motion_ratio={s['motion_ratio']:8.4f}  "
                  f"P_motion={s['motion_power']:.3g}  P_noise={s['noise_power']:.3g}")
        if len(scores) > 10:
            print(f"... {len(scores)} windows total (--out to save all)")

    if args.labels:
        labels = load_labels(args.labels)
        by_label = {}
        for s in scores:
            ts = t0 + s["t"]
            for lab, start, end in labels:
                if start <= ts <= end:
                    by_label.setdefault(lab, []).append(s["motion_ratio"])
                    break
        print("\nlabel : n  median motion_ratio  p90")
        for lab, vals in sorted(by_label.items()):
            v = sorted(vals)
            print(f"{lab:12s} {len(v):4d}  {statistics.median(v):8.4f}  "
                  f"{v[int(0.9 * (len(v) - 1))]:8.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
