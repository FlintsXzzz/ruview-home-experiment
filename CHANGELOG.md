# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.1.0] — 2026-12-14

First public release: the complete host-side experiment system, ready for
the first physical node.

### Added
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
