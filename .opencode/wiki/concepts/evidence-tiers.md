---
title: Evidence tiers
tags: [convention, evidence, claims]
sourceRefs: [README.md, docs/landscape.md]
lastReviewed: 2026-12-15
---

# Evidence tiers

Every load-bearing capability claim in this repo carries a tag:

- **[measured]** — real hardware plus a committed artifact.
- **[heuristic]** — DSP rule, accuracy unvalidated.
- **[benchmark]** — public dataset, author-run.
- **[synthetic]** — simulator only.
- **[stub]** — documented, not implemented.

Vendor and author numbers are *claims* until measured in the room; gates G1–G3
are the measuring instrument. See [[concepts/verification-gates]].

## Why it exists

The WiFi-sensing field has a reproducibility problem that 2026 surveys
quantify: a *Computer Communications* survey finds only a limited fraction of
CSI papers are potentially reproducible, and an *IEEE COMST* generalizability
survey attributes cross-room failures to domain shift. Stars and headline
accuracy numbers are not evidence. This convention is the cheapest defense
against importing someone else's author-run number into a gate threshold.
