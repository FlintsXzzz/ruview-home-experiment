---
title: Measurement harness (six host-side tools)
tags: [entity, tooling, harness, measurement, preregistration]
sourceRefs: [scripts/segments.py, scripts/trials.py, scripts/fuse.py, scripts/baseline.py, scripts/rssi_compare.py, scripts/scope.py, scripts/evaluate_g2.py, scripts/evaluate_g3.py, scripts/marker.py, config/gates.json, Makefile, README.md]
lastReviewed: 2026-12-15
---

# Measurement harness

Six host-side tools added 2026-12-14, implementing the buildable core of
[[concepts/implementable-backlog]]. They exist for one reason: make a gate run
reproducible and pre-registered, so a pass cannot be manufactured after seeing
the data. None of them measures anything by itself — every artifact stays
`[synthetic]` until a real board feeds it ([[concepts/evidence-tiers]]).

## What each tool does

| Tool | Job | Serves |
|---|---|---|
| `segments.py` | Plans the paced-breathing `segments.json` (`--targets 12,18 --secs 180`), validates an existing file, prints a metronome cue schedule via `--cues` | G3 |
| `trials.py` | Generates the walk-in/out ×10 and stationary protocols; `perturb` writes fan/microwave windows to a *separate* file | G2 |
| `fuse.py` | Merges per-node event streams (`any` / `n-of-m` / `majority`, voting nodes only, last-known-state carry-forward); `--report` scores every node and the fused stream side by side | G2 |
| `baseline.py` | Captures an empty-room baseline (`mean + k·std` of the amplitude-delta metric, per room + node count) and compares two baselines with a drift gate | G2 |
| `rssi_compare.py` | Same rows, two arms: CSI amplitudes vs scalar `rssi`, identical calibration and thresholds | claim test |
| `scope.py` | Loopback-only signal scope: per-subcarrier traces, phase strip, ON/OFF band, numeric readout. `--replay` a file, or `--follow` one still being written (real-time view of a live capture) | calibration aid |

## Conventions they share

- **Stdlib only.** No dependencies beyond what already existed (`paho-mqtt`
  for `mqtt_to_jsonl.py` alone). `requires-python >= 3.10`.
- **Replay rows are the unit of exchange** — `{ts, node_id, amplitudes[, rssi,
  phases, state]}` from `csi_receiver.py --replay`. The scope and the RSSI arm
  consume the same shape the evaluators do.
- **Pre-registration over post-hoc choice.** Segments and trials are written
  *before* capture; `marker.py` already warns that windows picked afterwards
  are how gates get gamed.
- **Exit codes carry the verdict**: `0` pass/stable, `1` drifted (baseline
  compare), `2` usage or IO error, problems to stderr.
- **Tests are arithmetic proof, not evidence** — 67 new tests, all synthetic
  fixtures, 159 total. A green suite says the maths works, never that a sensor
  saw a person.

## The pre-registration chain

```
make plan                                     # G3 cue schedule, no side effects
python3 scripts/trials.py --protocol walk10 --start now --out trials.json
python3 scripts/trials.py --perturb-out perturb.json --start now
python3 scripts/baseline.py capture --frames empty.jsonl --empty A,B --room office --out base.json
# ... capture ...
python3 scripts/fuse.py --events per-node.jsonl --policy n-of-m --min-nodes 2 \
    --report --empty A,B --trials trials.json
```

Two corrections found on contact with the code: `evaluate_g2` takes a single
`--perturb START,END` window and treats every non-`stationary` trial kind as a
walk, so perturb windows must live outside `trials.json`; and `--vitals-out`
already produced G3 samples, so the breathing work shrank to the segment
planner.

## Rules that keep it honest

- A fused stream that passes while all its nodes fail is an **aggregation
  artifact**, not evidence — keep the per-node rows in the report.
- A baseline is valid only for its room and node count; a drifted baseline
  means G2's empty-room percentage is no longer comparable to earlier runs.
- `scope.py` is an oscilloscope, not a camera. Its disclaimer is fixed text:
  *Signal display — not body tracking. No pose, no identity, no image.*

- The live view is fed by a file, not a second socket: `scope.py --follow`
  reads the JSONL that `integrations/ravenscope/csi_udp.py --csi-record`
  writes, so one process owns UDP:5005. See
  [[entities/ravenscope-csi-frontend]] for that path end to end.

## What it still cannot do

Fusion policy is a hypothesis until two real nodes disagree in a real room.
The scope cannot show whether a model is right — only what the signal did.
Neither tool replaces the hardware blocker in `.arduino/next-todo.md`.
