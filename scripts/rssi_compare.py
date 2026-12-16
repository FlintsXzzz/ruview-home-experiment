#!/usr/bin/env python3
"""Compare presence from two feature granularities on IDENTICAL replay rows.

Question this answers: is RSSI a coarser presence signal than CSI? The repo
has no RSSI arm, so this script builds one from the *same* rows the CSI arm
consumes. The CSI arm delegates to csi_receiver.replay_events (mean absolute
per-subcarrier amplitude delta); the RSSI arm feeds one scalar per row
(|rssi[i] - rssi[i-1]|) through that same heuristic plumbing. Both arms share
calibration, the mean + k*std threshold and the state machine, so any
difference between them comes only from the feature.

Replay rows: {"ts": epoch|ISO, "node_id": int, "amplitudes": [float, ...],
"rssi": number, "seq": int (optional)}. rssi is the receiver's per-frame
header value (parse_frame output); rows without it are skipped by the RSSI
arm, and no field is invented in its place.

This compares features on identical input; it is NOT evidence that RuView
works.

Usage:
  python3 scripts/rssi_compare.py --frames dump.jsonl --empty 100,160 \
      --trials trials.json [--config config/gates.json]
  python3 scripts/rssi_compare.py --frames dump.jsonl --empty 100,160 \
      --trials trials.json --calibration-secs 10 --k 2.5 --out cmp.json
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import csi_receiver
import evaluate_g2


def _replay(rows, calibration_secs, k):
    """Both arms go through csi_receiver.replay_events with the same
    calibration window and k, so their calibration/threshold/state logic is
    literally the same code and only the per-frame metric differs."""
    return csi_receiver.replay_events(rows, calibration_secs, k=k)


def csi_events(rows, calibration_secs=60.0, k=3.0):
    """CSI arm: per-subcarrier amplitude-delta events (delegates to
    csi_receiver.replay_events)."""
    return _replay(rows, calibration_secs, k)


def rssi_events(rows, calibration_secs=60.0, k=3.0):
    """RSSI arm: the same heuristic on |rssi[i] - rssi[i-1]|.

    Each row's scalar rssi is fed as a one-element amplitude vector, so the
    heuristic's mean absolute delta is exactly |Δrssi| while calibration,
    threshold (mean + k*std) and the state machine are the CSI arm's own
    code. Rows without an rssi value cannot contribute an RSSI metric and are
    skipped; consecutive available rssi samples are compared.
    """
    rssi_rows = []
    for row in rows:
        rssi = row.get("rssi")
        if rssi is None:
            continue
        out = dict(row)
        out["amplitudes"] = [float(rssi)]
        rssi_rows.append(out)
    return _replay(rssi_rows, calibration_secs, k)


def _tuples(events):
    return [(e["ts"], e["state"] == "present") for e in events]


def _axis(a, b, lower_better):
    """Winner of one metric, or None when tied or unavailable."""
    if a is None or b is None or a == b:
        return None
    if (a < b) == lower_better:
        return "csi"
    return "rssi"


def _verdict(csi, rssi):
    axes = [
        (
            "empty_present_pct",
            csi.get("empty_present_pct"),
            rssi.get("empty_present_pct"),
            True,
        ),
        ("hit_rate", csi.get("hit_rate"), rssi.get("hit_rate"), False),
        (
            "median_latency_s",
            csi.get("median_latency_s"),
            rssi.get("median_latency_s"),
            True,
        ),
    ]
    csi_wins, rssi_wins = [], []
    for name, a, b, lower in axes:
        winner = _axis(a, b, lower)
        if winner == "csi":
            csi_wins.append(name)
        elif winner == "rssi":
            rssi_wins.append(name)
    if not csi_wins and not rssi_wins:
        return "the data does not separate the two arms (identical G2 outcomes)."
    if csi_wins and not rssi_wins:
        return (
            "CSI arm (per-subcarrier) is finer-grained on this data: better "
            + ", ".join(csi_wins)
            + "."
        )
    if rssi_wins and not csi_wins:
        return (
            "RSSI arm is finer-grained on this data: better "
            + ", ".join(rssi_wins)
            + "."
        )
    return (
        "the data does not cleanly separate the arms: CSI better on "
        + ", ".join(csi_wins)
        + "; RSSI better on "
        + ", ".join(rssi_wins)
        + "."
    )


def compare(rows, empty_window, trials, thresholds, calibration_secs=60.0, k=3.0):
    """Score both arms on the same rows and summarize the difference.

    delta is rssi - csi for each metric (None when either side is None, e.g.
    when empty-room coverage is incomplete). The verdict says which arm was
    finer-grained on this data or that the data does not separate them.

    Events from all nodes are merged into one timeline here: the claim under
    test is about feature granularity, not per-node scoring. Use
    evaluate_g2.evaluate_source for per-node gate results.
    """
    csi_res = evaluate_g2.evaluate(
        _tuples(csi_events(rows, calibration_secs, k)),
        empty_window,
        trials,
        thresholds,
    )
    rssi_res = evaluate_g2.evaluate(
        _tuples(rssi_events(rows, calibration_secs, k)),
        empty_window,
        trials,
        thresholds,
    )

    def delta(key):
        a, b = csi_res.get(key), rssi_res.get(key)
        if a is None or b is None:
            return None
        return round(b - a, 3)

    return {
        "csi": csi_res,
        "rssi": rssi_res,
        "delta": {
            "empty_present_pct": delta("empty_present_pct"),
            "hit_rate": delta("hit_rate"),
            "median_latency_s": delta("median_latency_s"),
        },
        "verdict": _verdict(csi_res, rssi_res),
    }


def _fmt(value):
    return "-" if value is None else f"{value:g}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frames", required=True, help="replay rows JSONL")
    ap.add_argument("--empty", required=True, help="START,END empty-room window")
    ap.add_argument("--trials", required=True, help="trials JSON file")
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--calibration-secs", type=float, default=60.0)
    ap.add_argument("--k", type=float, default=3.0)
    ap.add_argument("--out", default=None, help="write the full result JSON here")
    args = ap.parse_args(argv)

    try:
        rows = [
            json.loads(line)
            for line in Path(args.frames).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        start_s, end_s = args.empty.split(",", 1)
        empty_window = (evaluate_g2.parse_ts(start_s), evaluate_g2.parse_ts(end_s))
        trials = json.loads(Path(args.trials).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    thresholds = evaluate_g2.load_thresholds(args.config)
    result = compare(
        rows, empty_window, trials, thresholds, args.calibration_secs, args.k
    )

    print(
        f"{'arm':<6}{'empty_present_pct':>19}{'hit_rate':>10}{'median_latency_s':>18}"
    )
    for name in ("csi", "rssi"):
        res = result[name]
        print(
            f"{name:<6}{_fmt(res['empty_present_pct']):>19}"
            f"{_fmt(res['hit_rate']):>10}{_fmt(res['median_latency_s']):>18}"
        )
    d = result["delta"]
    print(
        "delta (rssi-csi): "
        f"empty_present_pct={_fmt(d['empty_present_pct'])} "
        f"hit_rate={_fmt(d['hit_rate'])} "
        f"median_latency_s={_fmt(d['median_latency_s'])}"
    )
    print(f"verdict: {result['verdict']}")

    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
