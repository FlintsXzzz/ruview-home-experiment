---
title: RuView (upstream project under test)
tags: [entity, upstream, wifi-csi, claims]
sourceRefs: [README.md, docs/landscape.md, PLAN.md]
lastReviewed: 2026-12-15
---

# RuView — ruvnet/RuView

MIT-licensed WiFi-CSI sensing stack: ESP32 mesh captures CSI, a sensing server
turns it into presence/motion/vitals/pose estimates, output goes to a dashboard
or MQTT. Commercial sibling: "Cognitum Seed" ($257 presale). Very active, beta,
**evidence contested**.

## Claim status (from the 4+3-lane primary-source audit, 2026-12-14)

| Claim | Tier | Basis |
|---|---|---|
| Presence / motion | `[heuristic]` | Real code, established CSI science; DSP rule, accuracy unvalidated |
| Breathing | `[heuristic]` | Same — no independent validation |
| Live 17-keypoint pose | `[stub]` | 3.0% PCK@20, `confidence=0` at runtime |
| Offline MM-Fi pose | `[benchmark]` | 82.69% PCK@20, author-run, unreproduced |

No independent party has reproduced any headline capability. Open upstream
issues that define the failure modes this repo gates against:

- **#1440** — presence at chance level under controls
- **#1521** — presence head never outputs "absent"
- **#2522** — 99.6% "present" in an empty room

Verdict adopted repo-wide: **safe to experiment, unsafe to rely on.**

Two peer-reviewed 2026 surveys back that verdict at literature scale rather
than issue-thread scale: a *Computer Communications* survey finds only a
limited fraction of CSI papers are potentially reproducible, and an *IEEE
COMST* generalizability survey attributes cross-room failures to domain shift
([[sources/wifi-sensing-spatial-mapping-2026-12]]).

## The three pose numbers — do not conflate

| Number | Protocol | Status |
|---|---|---|
| 92.9% PCK@20 | Project's own earlier pose evaluation | **Withdrawn.** A constant-pose model scored 100% under the same broken protocol, so the number measured the metric, not the system. Source: [[sources/wifi-sensing-video-corpus]] |
| 82.69% PCK@20 | Offline MM-Fi public dataset, author-run | `[benchmark]` — unreproduced by anyone else |
| 3.0% PCK@20 | Live model at runtime | `[stub]` — this is the one that matters for a home room |

The repo's own docs quote 82.69% and 3.0% and never mention 92.9%; the
withdrawal is sourced only from the external corpus analysis
([[sources/wifi-sensing-video-corpus]]), whose claim to upstream documentation
has not been verified against the RuView repo from here. Treat any single pose
percentage quoted without its protocol as meaningless.

## The one-line lesson this project extracts

Simulation success ≠ detection. A green Docker run or matching hash proves
reproducibility of synthetic input through a pipeline — never that a sensor saw
a human. That distinction is the reason [[concepts/verification-gates]] exists.
