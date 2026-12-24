#!/usr/bin/env python3
"""Evaluate the RF-DS presence estimator on genuine complex CSI (offline).

Consume canonical JSONL from ``scripts/datasets.py`` (with ``amplitudes``,
``phases`` and ``ts``). With ``--labels`` (a CSV with ``Label,Start Time,End
Time`` in epoch ms), reports SNR by label and presence accuracy against the
dataset's ground truth.

Example (PerCom 2026 WiSense monostatic-laptop dataset)::

    python3 scripts/datasets.py --input walking_HP/csi.csv --format csv \\
        --dataset monostatic-laptop --real-prefix csi1- --imag-prefix csi1- \\
        --ts-col unix_timestamp --out frames.jsonl
    python3 scripts/rfds.py --input frames.jsonl --fs 100 --bandwidth 160e6 \\
        --labels walking_HP/labels.csv

The default parameters match Table I of arXiv:2603.10845; no accuracy claim
is made by this script - it measures your data honestly.
"""

import argparse
import csv
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.rfds import RfdsTracker  # noqa: E402
from wraith.range_doppler import complex_frame  # noqa: E402


def load_labels(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [(r["Label"], float(r["Start Time"]) / 1000.0,
                 float(r["End Time"]) / 1000.0) for r in csv.DictReader(f)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", required=True)
    ap.add_argument("--fs", type=float, required=True)
    ap.add_argument("--bandwidth", type=float, default=160e6)
    ap.add_argument("--threshold", type=float, default=12.0,
                    help="SNR detection threshold in dB (paper: 12)")
    ap.add_argument("--majority", type=int, default=3)
    ap.add_argument("--labels", default=None)
    ap.add_argument("--near-max", type=float, default=2.0,
                    help="labelled zones <= this distance count as present")
    ap.add_argument("--out", default=None, help="write per-frame JSONL")
    args = ap.parse_args(argv)

    tracker = RfdsTracker(args.bandwidth, args.fs,
                          threshold_db=args.threshold,
                          majority=args.majority)
    labels = load_labels(args.labels) if args.labels else []
    by_label = {}
    tp = fp = tn = fn = 0
    out_lines = []
    try:
        with open(args.input, encoding="utf-8") as f:
            for i, line in enumerate(f, 1):
                if not line.strip():
                    continue
                row = json.loads(line)
                if "phases" not in row:
                    raise ValueError(f"line {i}: no phases (RF-DS needs I/Q)")
                ts = float(row["ts"])
                res = tracker.push(complex_frame(row["amplitudes"],
                                                 row["phases"]))
                if not res["ready"]:
                    continue
                rec = {"ts": ts, **res}
                if args.out:
                    out_lines.append(json.dumps(rec, sort_keys=True) + "\n")
                if labels:
                    lab = next((l for l, a, b in labels if a <= ts <= b), None)
                    if lab is not None:
                        by_label.setdefault(lab, []).append(res)
                        # Numeric distance-zone labels: <= near_max is present,
                        # larger zones and out/absent are not.
                        truth = None
                        if lab.isdigit():
                            truth = float(lab) <= args.near_max
                        elif lab in ("sit", "stand_up", "stand_down"):
                            truth = True
                        elif lab in ("out", "absent", "empty"):
                            truth = False
                        if truth is not None and bool(res["present"]) == truth:
                            if truth:
                                tp += 1
                            else:
                                tn += 1
                        elif truth is not None:
                            if truth:
                                fn += 1
                            else:
                                fp += 1
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.out:
        Path(args.out).write_text("".join(out_lines), encoding="utf-8")
        print(f"wrote {len(out_lines)} decisions to {args.out}", file=sys.stderr)
    if labels:
        print("label : n   present%   median SNR(dB)   median gate(m)")
        for lab, vals in sorted(by_label.items()):
            pct = 100.0 * sum(bool(v["present"]) for v in vals) / len(vals)
            print(f"{lab:12s} {len(vals):5d}  {pct:7.1f}%  "
                  f"{statistics.median(v['snr_db'] for v in vals):12.2f}  "
                  f"{statistics.median(v['gate_m'] for v in vals):12.2f}")
    if tp + fp + tn + fn:
        print(f"\nnear-vs-far (zones <= {args.near_max} m = present): "
              f"TP={tp} FP={fp} TN={tn} FN={fn} "
              f"accuracy={(tp + tn) / (tp + fp + tn + fn):.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
