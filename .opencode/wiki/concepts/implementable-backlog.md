---
title: What is implementable from the corpus (backlog)
tags: [concept, backlog, scope, ruview]
sourceRefs: [scripts/csi_receiver.py, scripts/evaluate_g2.py, scripts/evaluate_g3.py, scripts/episodes.py, .arduino/next-todo.md]
lastReviewed: 2026-12-14
---

# What is implementable from the corpus

Filter applied to the 24-video corpus ([[sources/wifi-sensing-video-corpus]]):
keep only what (a) has real code or established CSI science behind it, (b) can
be built here, and (c) moves a gate in [[concepts/verification-gates]] or
removes a documented failure mode.

Most of the corpus is **not** implementable as claimed. The implementable core
is small and mostly host-side.

## The implementable set (all built 2026-12-14)

| # | Item | Why the sources justify it | Gate / effect | Effort |
|---|---|---|---|---|
| 1 | **Paced-breathing segment generator (`segments.json`)** | G3 sample capture already exists (`csi_receiver.py --vitals-out`), but `evaluate_g3.py --segments` must be hand-written JSON — and hand-picked windows are how gates get gamed (the `marker.py` warning). Needs planner + validator | Makes G3 executable *and* pre-registered: segments fixed before capture, cue schedule printed for the metronome | Low |
| 2 | **Multi-node fusion layer** | Every credible demo used ≥2 boards; the single-board creators (Cyb3rMaddy) report instability. `evaluate_g2.evaluate` scores one merged event list — `load_events_by_node` exists but no fusion, and `evaluate_source` runs systems separately | Attacks the #2522 failure mode (99.6% present in an empty room reads as a calibration/multi-node problem, not a model problem) | Medium |
| 3 | **RSSI-vs-CSI A/B path** | The Action Lab's specific claim — RSSI is coarser than CSI — is testable with the same firmware and evaluator, and the repo had no RSSI arm before this | Produces a `[measured]`-class comparison nobody in the corpus actually shows numerically | Low–med |
| 4 | **Honest live scope (signal-only)** | Calibration and perturbation diagnosis are blind without seeing amplitude/phase per subcarrier; RavenScope-style tooling is what makes the demos persuasive | Calibration aid for G2/G3. Must be labeled *signal display — not body tracking*, or it becomes the exact deception the corpus warns about | Medium |
| 5 | **Trial scaffolding** | "Walk in/out ×10" plus perturbation windows are currently typed by hand; `marker.py` already exists | Removes protocol transcription errors from G2 | Low |
| 6 | **Empty-room baseline + drift tracking** | Baseline subtraction is named in the corpus as a determinant of real-world performance; `PresenceHeuristic` calibrates once per run only | Multi-day drift comparison; feeds G2 empty-room % | Low–med |

All of 1–6 can be built and unit-tested today, and every artifact stays
`[synthetic]` until a real board produces input — see
[[concepts/evidence-tiers]]. Host work must never be logged at `target` stage.

## Only after node 1 / node 2 exist

- **N-of-M fusion validation** (depends on item 2) — the fusion policy is a
  hypothesis until two real nodes disagree in a real room.
- **Multi-window perturbation scoring** — `evaluate_g2` takes a single
  `perturb_window`; fan and microwave want separate labeled windows.
- **G4 fall heuristic** (optional) — upstream threshold pipeline exists at
  `[heuristic]`; the repo needs a trial type and report line, nothing more.
  Safe proxies only, never a real fall.
- **Drone-style 1-TX / 8-RX localization** — the Espressif demo is real but
  needs 8 receivers (~8 boards); out of scope for a $54 rig.

## Not implementable as claimed — do not build

| Claim | Why not |
|---|---|
| Live 17-keypoint pose | 3.0% PCK@20 live, `confidence=0`; the 92.9% figure was withdrawn because a constant-pose model scored 100% under the same protocol |
| Identity / biometric recognition | Research-stage signal signatures, not a working universal identifier |
| Hidden-weapon detection, rubble victim search, clinical vitals | Asserted by promotional videos only; narration itself concedes noise, calibration and compute limits |
| "Router sees through your walls" (consumer) | Commercial motion detection ≠ Wi-Fi imaging; retail attempts died (Linksys Aware 2024, Plume Sense 2026) |
| mmWave radar, satellite SAR | Different modality entirely — relevant only as pivot targets (LD2410/LD2450) or as context |

## Recommended order

1 → 2 → 3, with 5 done alongside 2 (fusion needs clean trials). Item 4 only
if calibration proves mysterious in practice; item 6 once a room has a
baseline worth comparing.

Rationale: item 1 unblocks an existing gate, item 2 targets the one failure
mode the upstream issue tracker documents most clearly, and item 3 buys a
numeric claim for almost no work.

## Status — implemented 2026-12-14

All six are built, tested and documented; see [[entities/measurement-harness]]
for the toolchain and `CHANGELOG.md` (Unreleased) for the file-level record.

| # | Landed as | Serves |
|---|---|---|
| 1 | `scripts/segments.py` — planner + validator + `--cues` | G3 |
| 2 | `scripts/fuse.py` — `any` / `n-of-m` / `majority` + `--report` | G2 |
| 3 | `scripts/rssi_compare.py` — CSI vs RSSI on identical rows | claim test |
| 4 | `scripts/scope.py` + `docs/scope.md` — loopback, replay-only | calibration aid |
| 5 | `scripts/trials.py` — walk10 / stationary / perturb | G2 |
| 6 | `scripts/baseline.py` — capture + drift gate (`baseline_drift_max_pct`) | G2 |

67 new tests (159 total), stdlib only. Three corrections surfaced during
implementation, all now reflected in the code:

- `evaluate_g3`'s sample side was never missing — `csi_receiver.py
  --vitals-out` already writes the rows — so item 1 shrank to the segment
  planner and validator.
- `evaluate_g2` accepts one `--perturb START,END` window and treats every
  non-`stationary` trial kind as a walk, so perturb windows are generated into
  their own file by `trials.py --perturb-out`.
- `rssi_compare` needed `csi_receiver.replay_events` to accept `k`; it does now,
  which also removed a monkeypatch of `PresenceHeuristic` a reviewer would have
  flagged.

Still open from the "after node 1 exists" list below: fusion policy and
multi-window perturbation scoring are hypotheses until hardware produces
disagreeing nodes. Nothing here upgrades a gate's verdict by one tier.
