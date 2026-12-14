# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.1.2] — 2026-12-14

### Fixed (swarm batches 1–2: correctness, security, docs)
- No false PASS paths: BE-magic frames rejected (were garbage-parsed),
  G3 empty/min-sample segments fail closed, G2 unknown-time coverage
  and reversed trials invalid, multi-node scored per node (quorum
  reported beside all-pass), sustained-hit rule (≥2 s ON in first 10 s)
  + Wilson CI + median/p90 latency, evaluator exit codes reflect verdict.
- Receiver: seq-discontinuity skip, calibration minimum samples +
  recorded calibration stats, per-node fps + zero-frame stats windows,
  `--allow-source` CIDR allowlist, duplicate node-id/IP warnings.
- Stationary-presence diagnostic trial (reported, not gated) — the
  heuristic is a motion detector; G2 pass now reads accordingly.
- Ground-truth marker script (`scripts/marker.py`, sha256-cited trials),
  min-duration flicker/dwell normalization for control comparisons.
- Security: ESPHome API encryption + OTA password secrets, MQTT
  env credentials/TLS option, gitignore for presence outputs, CI
  SHA-pinning + `contents: read` + Python 3.10–3.12 matrix + tag/version
  guard, poke rate caps, broader secret scan.
- Docs/presentation: documentation index, spend-path reconciliation,
  evidence tiers applied, stale-status fixes, ≤20% operator alignment.

## [0.1.1] — 2026-12-14

### Added
- MQTT→JSONL capture for the ESPectre control arm, markdown link
  checker in CI, `make smoke` synthetic pipeline demo, episodes
  summarizer, receiver Tier-2 vitals stream + `--stats-out` JSONL,
  ESPHome templates verified against live docs.

## [0.1.0] — 2026-12-14

First public release: the complete host-side experiment system, ready for
the first physical node.

### Added (hour-loop passes, same day)
- G1 yield scorer (`scripts/evaluate_g1.py`): min-fps gate over receiver
  stats logs — the previously unscored `g1_min_hz` threshold now has a tool.
- G2 comparison verdict: both-axes / split-decision summary for the
  RuView-vs-ESPectre head-to-head.
- Receiver `--replay` mode: recorded amplitudes JSONL through the
  heuristic without UDP (learning-path Stage 2 tie-in).
- Architecture doc with mermaid system diagram; SVG banner; repo topics;
  MIT LICENSE; Makefile (`make check`); issue/PR templates; dependabot;
  SECURITY/CONTRIBUTING. ESPHome templates verified against live
  ESPHome docs (Context7).

### Added (initial system)
- DIY build guide (docs/diy-build.md): ESP32-S3 node + home 2.4 GHz router,
  ADR-018 CSI receiver (`scripts/csi_receiver.py`) with per-node adaptive
  presence heuristic and Tier-2 vitals-packet stream (`--vitals-out`).
- Gate evaluators: G2 presence scorer with ESPectre control-arm head-to-head
  and perturbation window; G3 paced-breathing MAE scorer (config/gates.json).
- Evidence loop: schema/secret-validated append-only log CLI
  (`.arduino/experiment-log.jsonl`), proof-stage discipline.
- Research adoption: landscape matrix (FOSS + proprietary), privacy-by-
  design rules, staged CSI learning path, alternatives pivot runbook,
  budget tiers (recommended 2-board buy ~$26–40), ESPHome Bermuda/LD2410
  pivot templates, repo-wide evidence-tier labeling.
- Step 0 host results: upstream verify.py PASS (bit-exact), wheel synthetic
  smoke PASS; Docker dashboard blocked (no runtime on host).
- CI: unittest suite + log validation on every push/PR.

### Known limitations
- No physical-node evidence yet: G1 (CSI yield) is the next gate.
- Receiver presence is an experimental heuristic ([heuristic] tier);
  vitals/pose outputs are node edge estimates, not measurements.
