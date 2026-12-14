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
    data = json.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
    return {
        "g1_min_hz": data.get("g1_min_hz", 15),
        "g2_empty_max_present_pct": data.get("g2_empty_max_present_pct", 20.0),
        "g2_min_hit_rate": data.get("g2_min_hit_rate", 0.9),
        "g3_max_mae_bpm": data.get("g3_max_mae_bpm", 2.0),
    }


def run_smoke():
    th = _thresholds()

    # G1: six synthetic receiver stats windows at ~20 fps.
    stats_text = "\n".join(
        f"stats: {20.0 + (i % 3) * 0.1:.1f} fps, frames={200 * (i + 1)} bad=0 other=0"
        for i in range(6)
    )
    g1 = evaluate_g1.evaluate(evaluate_g1.parse_stats(stats_text), th)

    # G2: amplitudes replay — 10 s calm (calibration), motion at t=10.
    rows = [{"ts": float(t), "node_id": 1, "amplitudes": [10.0] * 4} for t in range(10)]
    rows += [{"ts": 10.0, "node_id": 1, "amplitudes": [40.0, 0.0, 40.0, 0.0]}]
    rows += [
        {"ts": float(t), "node_id": 1, "amplitudes": [40.0, 0.0, 40.0, 0.0]}
        for t in range(11, 21)
    ]
    events = csi_receiver.replay_events(rows, calibration_secs=10.0)
    ev_tuples = [(e["ts"], e["state"] == "present") for e in events]
    g2 = evaluate_g2.evaluate(
        ev_tuples,
        empty_window=(0.0, 10.0),
        trials=[{"enter": 10.0, "exit": 20.0}],
        thresholds=th,
    )

    # G3: synthetic perfectly-paced 12 BPM samples.
    samples = [(100.0 + 10 * i, 12.0) for i in range(7)]
    g3 = evaluate_g3.evaluate(
        samples, [{"start": 100.0, "end": 160.0, "target_bpm": 12.0}], th
    )

    return {"g1": g1, "g2": g2, "g3": g3, "events": len(events)}


def main(argv=None):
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
