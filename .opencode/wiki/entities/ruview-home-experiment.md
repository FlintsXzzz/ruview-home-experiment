---
title: wraith-wifi-sensing (this repo; formerly ruview-home-experiment)
tags: [entity, experiment, wifi-csi, rssi, wraith]
sourceRefs: [README.md, PLAN.md, docs/wraith.md, docs/architecture.md, docs/diy-build.md, config/gates.json]
lastReviewed: 2026-12-23
---

# wraith-wifi-sensing

> Renamed 2026-12-23: the software is **Wraith**; the GitHub repo is
> `wraith-wifi-sensing` (formerly `ruview-home-experiment`). Older log entries
> keep the historical name.

A measurement harness, not a product: flash cheap ESP32-S3 nodes, run them in
one real room, and score RuView's presence/breathing claims against gates that
were fixed before measurement. Upstream RuView is used **as-is** — Docker image
plus versioned firmware bundles pinned by digest/checksum — never forked. See
[[entities/ruview-upstream]].

## Pipeline

```
ESP32-S3 (ADR-018 CSI over UDP:5005)
   └─> RuView sensing server ─> dashboard / Home Assistant (MQTT)
   └─> scripts/csi_receiver.py ─> presence events (JSONL)
        └─> scripts/evaluate_g2.py / evaluate_g3.py ─> gate scores
             └─> .arduino/experiment-log.jsonl (proof-staged evidence)
```

Hardware: 3× ESP32-S3-DevKitC-1 (8 MB), USB cables/adapter, existing 2.4 GHz
router, laptop/Pi aggregator. ~$54 full rig; the recommended first buy is
2 boards (~$26–40) — one node plus the ESPectre control arm.

## Layout and responsibilities

| Path | Role |
|---|---|
| `PLAN.md` | Weekend protocol: buy list, one-node-first flashing, calibration, G1–G4, Home Assistant step, decision tree |
| `scripts/` | CSI receiver (+replay, Tier-2 vitals), UDP poke, MQTT→JSONL capture, G1/G2/G3 evaluators, evidence-log validator, link checker, synthetic smoke demo |
| `config/gates.json` | Gate thresholds in machine-readable form |
| `tests/` | stdlib `unittest` over **synthetic fixtures** — arithmetic proof only, never evidence about a real sensor |
| `.arduino/` | Maintainer loop state: goal/criteria, board profile, `next-todo.md` (read first), append-only evidence log |
| `docs/` | DIY build, architecture, landscape, privacy, learning path, FAQ, control arm, pivot runbook, budget |

The test suite's non-evidentiary status is a deliberate rule, not a gap — see
[[concepts/evidence-tiers]].

## Status (2026-12-14)

Step 0 host half done: `verify.py` PASS and wheel smoke PASS, artifacts in
`.arduino/evidence/host/`. The Docker dashboard check is **blocked** — no
container runtime on the host. No physical-node evidence exists. Next action:
DIY node 1 per `docs/diy-build.md`, tracked as issue #2.

## Non-goals

Pose, heart-rate accuracy, sleep staging/apnea, person counting, Matter. The
upstream docs themselves label these experimental, first-cut, or stubbed — a
live pose model at 3.0% PCK@20 with `confidence=0` at runtime is not a feature.

## Privacy rules (project-enforced, not advisory)

- CSI senses through walls: every household member is told when it runs.
- Server HTTP binds loopback only; UDP ingest is allowlist-only.
- API token generated locally, never committed; WiFi passwords in a local
  password-file, never in the repo.
- Not a medical or safety device. No real fall tests.

Details: `docs/privacy.md`.
