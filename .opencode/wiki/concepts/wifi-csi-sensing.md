---
title: WiFi CSI sensing
tags: [wifi, csi, physics, esp32, limits]
sourceRefs: [docs/architecture.md, docs/diy-build.md, docs/research/wifi-sensing-spatial-mapping-2026-12-15.md]
lastReviewed: 2026-12-15
---

# WiFi CSI sensing

Channel State Information: per-subcarrier amplitude and phase of the channel
between two radios, extracted from a received frame. Every packet already
carries it; sensing is a by-product of communication.

## What this project captures

ESP32-S3 → per-subcarrier I/Q from AP frames over ADR-018 UDP to port 5005.
One antenna, 20 MHz, subcarrier count varies by bandwidth and packet type
(`docs/architecture.md`). Amplitude is usable; phase drifts with CFO/SFO and
AGC steps, which is why gain lock and baseline normalization are prerequisites
rather than optimizations.

## The resolution ceiling

Range resolution is `c/2B` — arithmetic, not implementation quality:

| Bandwidth | Range resolution |
|---|---|
| 20 MHz (ESP32) | 7.5 m |
| 80 MHz | 1.88 m |
| 160 MHz | 0.94 m |
| 2.16 GHz (60 GHz DMG) | ~7 cm |

At 20 MHz the resolution cell is larger than a room, and one antenna carries
no angle information. So a single ESP32 link can report *that* the channel
changed, never *where*. Localization requires multi-link geometry (RTI,
fusion) or arrays — never better DSP on the same two streams.

## Consequence

Presence and motion are reachable. Pose, silhouette, and room mapping are not,
and not because of effort. See [[concepts/evidence-tiers]] for how claims get
graded, and the research report at
[[sources/wifi-sensing-spatial-mapping-2026-12]] for the state of the art.
