---
title: Verification gates and proof stages
tags: [concept, methodology, gates, evidence]
sourceRefs: [PLAN.md, config/gates.json, docs/alternatives-pivot-runbook.md, docs/espectre-control-arm.md]
lastReviewed: 2026-12-15
---

# Verification gates and proof stages

Two independent axes stop a working-looking demo from being mistaken for a
working sensor.

## Axis 1 — proof stages

An artifact only counts at the stage it was produced:

```
host ──> target ──> system ──> deployment
```

`host` = code runs on a laptop against synthetic input. `target` = one real
board produces real CSI. `system` = board + server + evaluator agree on a real
room. `deployment` = it keeps working unattended. Nothing counts without an
observation at that stage, recorded in `.arduino/experiment-log.jsonl`.

Today: host only. Dashboard check blocked (no container runtime), zero
physical-node evidence.

## Axis 2 — gates (thresholds in `config/gates.json`)

| Gate | Protocol | Pass |
|---|---|---|
| **G1 yield** | All nodes, 10 min steady | ≥15 Hz sustained, no stalls/ENOMEM |
| **G2 presence** | (a) empty room 10 min; (b) walk in/out ×10 | (a) "present" ≤20% of the time; (b) ≥9/10 detected (≥2 s ON within first 10 s), latency logged; plus a 5-min stationary diagnostic (reported, not gated — the heuristic is motion-based) |
| **G3 breathing** | 1 still occupant, metronome-paced 12/min then 18/min, 3 min each | MAE ≤2 brpm vs paced rate. Hardest gate by physics — see [[concepts/wifi-csi-sensing]] |
| **G4 fall heuristic** (optional) | Sudden sit-down on couch / weighted-box drop, ×5 | Alert recorded or not, latency noted. **No real falls, ever.** |

G2 is the load-bearing gate: it separates empty-room false-present from real
walk-ins, which is precisely the split the upstream failure issues live in
([[entities/ruview-upstream]]). A fan + microwave perturbation window runs
after G2 to test what ISP products skip.

## The control arm

During G2, **ESPectre** (GPL-3.0, ESPHome-native, motion-only by design, ships
datasets and CI) runs in the same room through the same evaluator. RuView
presence is therefore judged **head-to-head against a known-working baseline**,
not absolutely. Recording format: `docs/espectre-control-arm.md`.

## Spend path and stop conditions

1 node (~$10) → pass G1/G2 → scale to the full rig (~$54). Failures are
bounded, not open-ended: G1 gets 2 iterations, then stop and document.
Per-gate pivot guidance lives in `docs/alternatives-pivot-runbook.md`; the
common exit is mmWave (LD2410/LD2450) for presence and vitals.
