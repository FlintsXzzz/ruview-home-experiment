#!/usr/bin/env python3
"""Synthetic end-to-end smoke demo (make smoke).

Exercises the whole host pipeline on invented data — receiver replay ->
presence events -> G1/G2/G3 evaluators — and prints PASS/FAIL per gate.
This validates the *tooling arithmetic* only. It is not, and must never
be logged as, sensor evidence (proof stage: host, synthetic).

Usage: python3 scripts/smoke.py   (or: make smoke)
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import csi_receiver
import evaluate_g1
import evaluate_g2
import evaluate_g3


def _thresholds():
    cfg = Path(__file__).resolve().parents[1] / "config" / "gates.json"
    return evaluate_g2.load_thresholds(
        cfg,
        {
            "g1_min_hz": 15,
            "g2_empty_max_present_pct": 20.0,
            "g2_min_hit_rate": 0.9,
            "g3_max_mae_bpm": 2.0,
            "g3_min_samples": 3,
        },
    )


def run_smoke():
    th = _thresholds()

    # G1: sixty synthetic receiver stats windows (~10 min at 10 s cadence) at ~20 fps.
    stats_text = "\n".join(
        f"stats: {20.0 + (i % 3) * 0.1:.1f} fps, frames={200 * (i + 1)} bad=0 other=0"
        for i in range(60)
    )
    g1 = evaluate_g1.evaluate(evaluate_g1.parse_stats(stats_text), th)

    # G2: amplitudes replay — 10 s calm (calibration; first event at t=10
    # absent), motion from t=12. Empty window starts at the first event
    # so coverage is complete (pre-first-event time is unknown, by design).
    rows = [{"ts": float(t), "node_id": 1, "amplitudes": [10.0] * 4} for t in range(12)]
    rows += [
        {
            "ts": float(t),
            "node_id": 1,
            "amplitudes": [40.0, 0.0, 40.0, 0.0]
            if t % 2 == 0
            else [0.0, 40.0, 0.0, 40.0],
        }
        for t in range(12, 21)
    ]
    events = csi_receiver.replay_events(rows, calibration_secs=10.0)
    ev_tuples = [(e["ts"], e["state"] == "present") for e in events]
    g2 = evaluate_g2.evaluate(
        ev_tuples,
        empty_window=(10.0, 12.0),
        trials=[{"enter": 12.0, "exit": 20.0}],
        thresholds=th,
    )

    # G3: synthetic perfectly-paced 12 BPM samples.
    samples = [(100.0 + i, 12.0) for i in range(61)]
    g3 = evaluate_g3.evaluate(
        samples, [{"start": 100.0, "end": 160.0, "target_bpm": 12.0}], th
    )

    return {"g1": g1, "g2": g2, "g3": g3, "events": len(events)}


def main(argv=None) -> int:
    import argparse

    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args(argv)
    res = run_smoke()
    ok = res["g1"]["pass"] and res["g2"]["pass"] and res["g3"]["pass"]
    print(json.dumps(res, indent=2))
    print(
        "SMOKE PASS (synthetic — tooling only, not sensor evidence)"
        if ok
        else "SMOKE FAIL"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
