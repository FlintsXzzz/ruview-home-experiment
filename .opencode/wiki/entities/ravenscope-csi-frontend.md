---
title: RavenScope CSI frontend
tags: [frontend, ravenscope, csi, integration, ui]
sourceRefs:
  - integrations/ravenscope/csi_udp.py
  - integrations/ravenscope/apply.py
  - integrations/ravenscope/README.md
  - scripts/scope.py
  - scripts/fake_csi_node.py
  - docs/integrations/ravenscope-csi.md
  - tests/test_ravenscope_csi_backend.py
lastReviewed: 2026-12-15
---

# RavenScope CSI frontend

A modified [RavenScope](https://github.com/tmanish/raven-scope) whose capture
backend reads ESP32 **CSI** frames instead of laptop **RSSI**, plus our
existing scope as its live signal graph. It is the "seeing through walls"
YouTube demo rebuilt so it does not claim more than amplitude can support.

Inspired by The Action Lab, *Seeing Through Walls Using Nothing but Wi-Fi*
(`youtu.be/R8VM2NlWVZQ`). Design decisions below diverge from that video
deliberately; see [[concepts/verification-gates]] for why.

## Why the seam is capture, not UI

RavenScope's `capture/ruview_csi.py` only *probes* for the `ruview` wheel and
lists extractor class names — it never accepts a frame. So a fork that "adds
CSI support" has exactly one honest shape: a sixth `CaptureBackend` returning
`Sample(links={key: value})`. Everything downstream (Hampel despike → EMA
baseline → residual RMS → energy vs calibrated noise floor → room state
machine) is unchanged and already tested upstream.

## The four-file patch

`integrations/ravenscope/apply.py` installs it: one new module plus three
anchored patches, idempotent, exit 3 when an anchor is gone rather than
mis-patching a different version.

| Piece | What it does |
|---|---|
| `csi_udp.py` | binds UDP:5005, decodes ADR-018, `20*log10` amplitude → dB, one `Sample` per tick, optional JSONL tee |
| `capture/__init__.py` | `select_backend("csi")` |
| `cli.py` | `--backend csi`, `--csi-bind/-port/-nodes/-granularity/-record`, replaces the RuView note with an honest one |
| `engine.py` | honours `backend.sectors = False` |

See [[concepts/wifi-csi-sensing]] for the frame layout and physics, and
[[entities/ruview-upstream]] for the firmware side.

## Decisions worth remembering

1. **dB conversion is the whole trick.** The DSP was tuned for RSSI
   magnitude. Raw amplitudes (0..181) saturate the energy ratio on every
   frame; `20*log10` lands them in the same ~0..45 dB regime. `[heuristic]`.
2. **No sectors.** RavenScope splits its link list into three groups for
   left/center/right. With CSI those groups are node ids or subcarrier
   indices — fabricated geometry. `sectors = False` and an empty panel beat a
   confident wrong label.
3. **Node-mean granularity is a low-pass filter over subcarriers.** A
   phase-rotated ripple cancels in the mean; only in-phase (common-mode)
   modulation survives. Discovered while the synthetic node produced zero
   energy during a "walk". If real hardware looks deaf at `node`
   granularity, try `subcarrier` before blaming the radio. `[synthetic]`
4. **One UDP owner.** `--csi-record` writes `scripts/scope.py`'s exact replay
   schema, and `scope.py --follow` tails that file. Two processes never race
   for the socket, and the graph inherits the existing
   "not body tracking" disclaimer.
5. **Firmware needs no modification.** SSID, target IP/port, node id, edge
   tier and LED behaviour are NVS — `provision.py` writes them, no reflash.
   The video's "lightly modified firmware" is config, not code. The one real
   build difference is the DevKitC overlay: the default build enables display
   support whose runtime probe false-positives on a panel-less board and
   drops CSI yield to 0 pps.
6. **Full-screen is a browser flag**, not a code change (`--kiosk --app=`).

## Verification (no hardware, 2026-12-15)

`[synthetic]` end-to-end: 799 frames at 20 Hz → backend → record → 773 rows
tailed live by the scope; headless state line `EMPTY → STILL → MOTION →
STILL` across the synthetic walk, peak energy 0.39 vs `motion_enter` 0.28.
With a 0.4 s calibration the same walk peaked at 0.24 — calibration length
moves the noise floor, so a short calibration makes the frontend look deaf.

Suite at 184 tests (21 backend/installer + 4 follow-mode). What none of it
proves: a room, a person, or a board.

## Open questions

- Does a real node's per-node mean lose the motion that subcarrier mode sees,
  or is the aggregate path change large enough on its own?
- Does `--interval 0.2` (5 Hz) suffice for the 16-sample motion window at
  20 Hz input, or should the backend downsample deliberately instead of
  letting `read()` sample the last frame of each tick?
- Should `fake_csi_node` also emit `0xC5110002` vitals packets so the
  "locked extractors" path gets exercised end-to-end?
