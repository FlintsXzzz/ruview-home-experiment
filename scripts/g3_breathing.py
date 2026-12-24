#!/usr/bin/env python3
"""Score the G3 paced-breathing gate with Wraith's actual estimator.

Unlike a synthetic fixture, this runs the production functions from
``wraith.csi`` (variance-ratio subcarrier selection, Hampel despike, linear
detrend, Goertzel breathing-band estimate) over a *public paced-breathing
CSI dataset* whose filename or truth column gives the metronome rate in BPM.

Verified dataset: AlbanyArmenta0711/WiFi-CSI-MiningTool (GPLv3; 17 subjects,
paced at 9/12/15/18/21 BPM, Linux 802.11n CSI Tool, 90 subcarriers).
Download the CSVs yourself - this repo never vendors third-party data.

Usage::

    python3 scripts/g3_breathing.py --data ~/wifi-csi-mining/Datasets/Subjects/Breathing \\
        --pattern 'S*_AMP_PHASE/*.csv'
    python3 scripts/g3_breathing.py --data ~/wifi-csi-mining/Datasets/Subjects/Breathing \\
        --pattern 'S10_AMP_PHASE/*.csv' --out g3.json

Output is `[benchmark]`-tier: it validates the estimator on recorded CSI,
not Wraith's live accuracy in your room.
"""

import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.csi import (  # noqa: E402
    breathing_estimate, detrend_linear, hampel_series, variance_ratio_select,
)

RATE_RE = re.compile(r"(?:^|[_-])(\d{1,2})(?:bpm)?\.csv$", re.IGNORECASE)


def truth_from_name(path: Path):
    """Paced BPM from names like ``s10_15BPM.csv`` or ``s12_15.csv``."""
    m = RATE_RE.search(path.name)
    return int(m.group(1)) if m else None


def load_csv(path: Path, fs_hint=None):
    """Read a headerless CSI CSV -> (fs, [(ts, amplitudes), ...]).

    Supports AMP_PHASE (``ts, 90 amps, 90 phases``) and amplitude-only
    (``90 amps``) layouts. Rates are taken from timestamps when present,
    otherwise from ``--fs``; never silently invented.
    """
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for rec in csv.reader(f):
            if not rec:
                continue
            vals = []
            for cell in rec:
                try:
                    vals.append(float(cell))
                except ValueError:
                    vals = []
                    break
            if len(vals) >= 90:
                rows.append(vals)
    if not rows:
        raise ValueError("no numeric CSI rows")
    if len(rows[0]) >= 181:  # AMP_PHASE: timestamp + 90 amps + 90 phases
        ts = [r[0] for r in rows]
        amps = [r[1:91] for r in rows]
        deltas = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
        if not deltas:
            raise ValueError("timestamps are not increasing")
        fs = 1.0 / deltas[len(deltas) // 2]
        return fs, list(zip(ts, amps))
    if fs_hint:
        return float(fs_hint), [(i / float(fs_hint), r[:90])
                                for i, r in enumerate(rows)]
    raise ValueError("amplitude-only CSV needs --fs (no timestamps in file)")


def estimate_windows(rows, fs, window_s=20.0, hop_s=None,
                     top_k=8, conf_min=0.05):
    """Run Wraith's breathing pipeline over non-overlapping windows."""
    n = int(round(window_s * fs))
    step = int(round((hop_s if hop_s else window_s) * fs))
    if n < 16 or step < 1:
        raise ValueError("window/hop too short for the sample rate")
    out = []
    for start in range(0, len(rows) - n + 1, step):
        chunk = rows[start:start + n]
        matrix = [r[1] for r in chunk]
        selected = variance_ratio_select(matrix, k=top_k)
        if not selected:
            continue
        best_var, best_col = -1.0, None
        for j in selected:
            col = detrend_linear(hampel_series([r[j] for r in matrix]))
            v = sum(x * x for x in col) / len(col)
            if v > best_var:
                best_var, best_col = v, col
        bpm, conf = breathing_estimate(best_col, fs)
        if conf >= conf_min:
            out.append({"t": chunk[0][0], "bpm": bpm, "conf": conf})
    return out


def evaluate(paths, window_s=20.0, hop_s=None, conf_min=0.05,
             top_k=8, fs_hint=None):
    per_file = []
    errors = []
    by_rate = {}
    rate_errors = {}
    n_windows = 0
    n_total = 0
    for path in paths:
        truth = truth_from_name(path)
        if truth is None:
            raise ValueError(f"cannot read paced BPM from filename {path.name}")
        fs, rows = load_csv(path, fs_hint=fs_hint)
        n = int(round(window_s * fs))
        step = int(round((hop_s if hop_s else window_s) * fs))
        total = max(0, (len(rows) - n) // step + 1) if n > 0 and step > 0 else 0
        est = estimate_windows(rows, fs, window_s=window_s, hop_s=hop_s,
                               top_k=top_k, conf_min=conf_min)
        errs = [abs(e["bpm"] - truth) for e in est]
        per_file.append({
            "file": path.name, "truth_bpm": truth, "fs": round(fs, 2),
            "windows": len(est), "total_windows": total,
            "coverage": round(len(est) / total, 3) if total else None,
            "mae_bpm": round(statistics.mean(errs), 2) if errs else None,
            "median_bpm": round(statistics.median(e["bpm"] for e in est), 2)
            if est else None,
            "median_conf": round(statistics.median(e["conf"] for e in est), 3)
            if est else None,
        })
        errors.extend(errs)
        rate_errors.setdefault(truth, []).extend(errs)
        by_rate.setdefault(truth, []).extend(e["bpm"] for e in est)
        n_windows += len(est)
        n_total += total
    return {
        "gate": "G3-paced-breathing",
        "tier": "benchmark",
        "note": "Public recorded CSI scored with Wraith's production estimator; "
                "not live evidence about this room.",
        "files": len(paths),
        "windows": n_windows,
        "total_windows": n_total,
        "coverage": round(n_windows / n_total, 4) if n_total else None,
        "conf_min": conf_min,
        "mae_bpm": round(statistics.mean(errors), 3) if errors else None,
        "by_truth_bpm": {
            str(rate): {"n": len(vals),
                        "median_est_bpm": round(statistics.median(vals), 2),
                        "mae_bpm": round(statistics.mean(rate_errors[rate]), 2)}
            for rate, vals in sorted(by_rate.items())
        },
        "per_file": per_file,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True, help="directory with paced CSI CSVs")
    ap.add_argument("--pattern", default="**/*.csv",
                    help="glob inside --data (default: **/*.csv)")
    ap.add_argument("--fs", type=float, default=None,
                    help="rate for headerless amplitude-only CSVs")
    ap.add_argument("--window", type=float, default=20.0,
                    help="analysis window in seconds (default: 20)")
    ap.add_argument("--hop", type=float, default=None)
    ap.add_argument("--conf-min", type=float, default=0.05)
    ap.add_argument("--top-k", type=int, default=8)
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    try:
        paths = sorted(Path(args.data).glob(args.pattern))
        if not paths:
            raise ValueError(f"no files match {args.pattern!r} in {args.data}")
        report = evaluate(paths, window_s=args.window, hop_s=args.hop,
                          conf_min=args.conf_min, top_k=args.top_k,
                          fs_hint=args.fs)
        gates = json.loads(Path(args.config).read_text(encoding="utf-8"))
        max_mae = float(gates["g3_max_mae_bpm"])
        min_samples = int(gates["g3_min_samples"])
        report["thresholds"] = {"max_mae_bpm": max_mae,
                                "min_windows": min_samples}
        report["pass"] = (report["mae_bpm"] is not None
                          and report["mae_bpm"] <= max_mae
                          and report["windows"] >= min_samples)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "per_file"},
                     indent=2))
    cov = report.get("coverage")
    cov_s = f", coverage {cov:.1%}" if cov is not None else ""
    print(f"verdict: {'PASS' if report['pass'] else 'FAIL'} "
          f"(MAE {report['mae_bpm']} <= {max_mae} bpm, "
          f"{report['windows']}/{report.get('total_windows', '?')} locked"
          f" >= {min_samples} windows{cov_s})", file=sys.stderr)
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
