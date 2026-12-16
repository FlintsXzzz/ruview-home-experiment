---
title: Wiki index
tags: [index]
sourceRefs: []
lastReviewed: 2026-12-15
---

# Wiki index

Content catalog for this repo's knowledge wiki. Every content page is listed
here with a one-line summary.

## Concepts

- [[concepts/evidence-tiers]] — the `[measured]`/`[heuristic]`/`[benchmark]`/
  `[synthetic]`/`[stub]` tags: what each means and why every capability claim
  carries one.
- [[concepts/implementable-backlog]] — what of the 24-video corpus is actually
  buildable here, and what was filtered out.
- [[concepts/verification-gates]] — the two axes that stop a demo passing as a
  sensor: proof stages and gates G1–G4.
- [[concepts/wifi-csi-sensing]] — CSI physics: bandwidth → range resolution,
  aperture → angle, why ESP32 phase is fragile.

## Entities

- [[entities/ravenscope-csi-frontend]] — the modified RavenScope: CSI backend,
  dB mapping, no-sector decision, honest firmware story.
- [[entities/measurement-harness]] — the six host-side tools (segments, trials,
  fuse, baseline, rssi_compare, scope) and the conventions they share.
- [[entities/ruview-home-experiment]] — this repo as an entity: scope,
  current status, what it is not.
- [[entities/ruview-upstream]] — ruvnet/RuView under test: claim table, the
  three pose numbers, the upstream issues that define the failure modes.

## Sources

- [[sources/wifi-sensing-spatial-mapping-2026-12]] — Dec 2026 external sweep:
  802.11bf/11bi status, 2026 reproducibility and generalizability surveys, the
  four-way decomposition of "spatial mapping", the physics ceiling.
- [[sources/wifi-sensing-video-corpus]] — 24-video corpus analysis (2026-12-14),
  including the withdrawn 92.9% pose protocol.
