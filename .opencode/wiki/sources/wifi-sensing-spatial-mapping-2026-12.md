---
title: WiFi sensing & spatial mapping research (2026-12)
tags: [research, 802.11bf, surveys, spatial-mapping, market]
sourceRefs: [docs/research/wifi-sensing-spatial-mapping-2026-12-15.md, docs/landscape.md]
lastReviewed: 2026-12-15
---

# WiFi sensing & spatial mapping research (2026-12)

Summary of `docs/research/wifi-sensing-spatial-mapping-2026-12-15.md`.

## Standards

- **802.11bf-2025** (26 Sep 2025): sensing is an official Wi-Fi function — an
  AP picks which stations to measure and receives their reports. Sub-7 GHz and
  60 GHz DMG.
- **802.11bi-2026** (23 Oct 2026): encrypts the join exchange. Identity
  privacy only — it does not hide what the radio reveals about a room. A
  privacy proposal was rejected during bf drafting ("definition of sensing
  privacy is not clear"). Beamforming feedback still describes the room in the
  clear (NDSS 2025, NSDI 2024 BFMSense).

## Literature consensus

Both 2026 surveys support the repo's "unsafe to rely on" verdict: results
degrade on new users/devices/rooms (domain shift), and most published results
are not rebuildable by a third party. This is peer-reviewed backing for
[[concepts/evidence-tiers]].

## Mapping decomposed

presence ▸ device-free 2D localization (fingerprinting, RTI, angle-based) ▸
pose/silhouette ▸ 3D reconstruction. Only presence is commodity. The strong
pose result (BeamLens, Nov 2026: 8.64 cm MPJPE) depends on a custom sparse
antenna array plus virtual-array synthesis — hardware this project lacks. 3D
point-cloud and depth results are dataset demos on MM-Fi, the same dataset
behind RuView's unreproduced pose benchmark.

Physics ceiling: 20 MHz → 7.5 m range resolution; see
[[concepts/wifi-csi-sensing]].

## Market

ISP-bundled WiFi motion is scaling (Comcast Xfinity since Aug 2026, opt-in;
Deutsche Telekom field tests). Retail standalone WiFi sensing remains dead
(Linksys Aware, Plume Sense). mmWave keeps the cm-level/through-wall-free
niche; cheap LD2410/LD2450 stays the budget still-presence path.

## Effect on this repo

[[entities/ruview-home-experiment]] needs no gate changes for this sweep. Two
citations added (landscape lesson 3, README research callout), one doc row,
and an open option: a BFI capture arm as a pivot when the failure mode is
signal quality rather than geometry.
