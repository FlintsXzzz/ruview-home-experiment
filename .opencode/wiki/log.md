---
title: Log
tags: [log]
sourceRefs: []
lastReviewed: 2026-12-15
---

# Log

Append-only. `## [date] op | title`.

## [2026-12-15] repair | index and log rebuilt after overwrite

`index.md` and `log.md` were overwritten during an ingest before the existing
wiki was noticed (the earlier file scan missed the hidden directory). Both are
rebuilt from the pages on disk; prior log entries from 2026-12-14 are not
recoverable and are represented here only by what the pages themselves record.
An accidental duplicate page `entities/gates-and-harness` was deleted —
`concepts/verification-gates` and `entities/measurement-harness` already cover
it in more detail.

## [2026-12-14] seed | initial wiki (reconstructed note)

Pages dated 2026-12-14 on disk: `entities/ruview-home-experiment`,
`entities/ruview-upstream`, `concepts/verification-gates`,
`sources/wifi-sensing-video-corpus` (19:37), then
`entities/measurement-harness` and `concepts/implementable-backlog`
(20:34–20:55). Original log wording lost; see those pages for content.

## [2026-12-15] ingest | WiFi sensing & spatial mapping research

External sweep (standards status, two 2026 surveys, spatial-mapping
literature, market) written to
`docs/research/wifi-sensing-spatial-mapping-2026-12-15.md`, summarized at
[[sources/wifi-sensing-spatial-mapping-2026-12]]. New concept page
[[concepts/wifi-csi-sensing]] (bandwidth/aperture/phase ceiling). Cross-linked
`docs/landscape.md` lesson 3 (802.11bf/11bi) and the README research callout
plus docs table. `python3 scripts/check_links.py` → OK.

## [2026-12-15] lint | findings

`wiki_lint` after the ingest: 0 dead sourceRefs, 0 dangling links, 0 missing
frontmatter. Stale flags on 2026-12-14 pages are mtime artifacts (files
touched today by this ingest) plus pre-existing drift against `PLAN.md`,
`config/gates.json` and `scripts/` — re-verify those pages against current
scripts before editing their claims. Orphan fixed by linking
[[entities/ruview-home-experiment]] from `concepts/verification-gates`.

## [2026-12-15] ingest | RavenScope CSI frontend

Built the "modified RavenScope" path: `integrations/ravenscope/csi_udp.py`
(ADR-018 → db → Sample), `apply.py` (4-file idempotent installer, anchored,
exit 3 on version drift), `scripts/scope.py --follow`, `scripts/fake_csi_node.py`,
21 backend/installer tests + 4 follow tests (suite 184), and
`docs/integrations/ravenscope-csi.md` + `integrations/ravenscope/README.md`.
Key findings filed to [[entities/ravenscope-csi-frontend]]: firmware config is
NVS (no patch needed), node-mean granularity cancels phase-rotated subcarrier
ripple (found via a zero-energy synthetic walk), sectors must be suppressed
for CSI links. Cross-linked [[concepts/wifi-csi-sensing]] and
[[entities/ruview-upstream]]. `check_links.py` → OK; `unittest discover` → 184 OK.
## [2026-12-15] lint | after the RavenScope ingest

`wiki_lint`: 12 pages (10 content), 0 orphans, 0 dangling, 0 uncataloged,
0 dead sourceRefs, 0 missing frontmatter. Orphan fixed by linking
[[entities/ravenscope-csi-frontend]] from [[entities/measurement-harness]]
(scope `--follow` note). Nine stale flags remain mtime artifacts: every
sourceRef is modified or untracked in the working tree, so a day-granular
comparison cannot clear them — not actionable without a commit.

