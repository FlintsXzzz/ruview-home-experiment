# Budget — best-value build for this project

Prices checked 2026-12-14 (live listings); treat as ranges — shipping and
region move totals more than board prices do. Upstream's own starter BOM
(3 nodes) is $54; the recommendation below spends less, because the first
risk to retire is *CSI yield on your router* (gate G1), not node count.

## Recommended: Tier 1+control (~$26–40)

Buy two boards, not one: board 2 is simultaneously the ESPectre control
node (PLAN Step 4b), a hot spare for swap-tests (board vs environment),
and the second mesh node later. One board saves ~$10 and costs you the
control arm and every clean A/B swap.

Topology note: Tier 1+control is a reduced 1-local-node + 1-control
topology — distinct from PLAN.md's full 3-node mesh + separate control
(Tier 2 below, ~$54+). Don't mix the two counts when ordering.

| Qty | Item | Spec (must match) | Est. price ea | Notes |
|-----|------|-------------------|---------------|-------|
| 2 | ESP32-S3-DevKitC-1 | **8 MB flash** (N8R2/N8R8 listings preferred) | $9–13 | Live anchors: N16R8 DevKitC-1 $9.97 (ShillehTek) — see warning below; clones $9–13 Amazon/AliExpress |
| 2 | USB-C cable | **data** cable, not charge-only | $3–5 | Charge-only cables fail flashing silently — most common $0 mistake |
| 1 | USB power adapter | any existing phone charger 5V/1A+ | $0 | Reuse what you own |
| — | Your router + laptop | 2.4 GHz AP, aggregator host | $0 | Already owned |

**Total: ~$26–40 + shipping.** Alternative board: Seeed XIAO ESP32S3
($7.49–14 live) — upstream firmware docs list it as supported ("any
ESP32-S3 with 8 MB flash works"); DevKitC-1 still preferred for bring-up
(USB-UART bridge, headers, easier probing).

## Tiers

| Tier | Contents | Approx. total | When |
|---|---|---|---|
| 0 | Your own ESP32-S3 (if owned) + existing cables/charger | $0 | Start tonight, docs/diy-build.md |
| **1+control ★** | 2 boards + 2 data cables (above) | **$26–40** | **Recommended buy** — G1 yield + G2 head-to-head ready |
| 2 | Upstream starter mesh: 3 nodes + cables + adapter | ~$54 (upstream BOM) | After G1/G2 pass on 1–2 nodes; breathing/multi-node geometry |
| 3 | Tier 2 + always-on aggregator (Pi Zero 2 W kit ~$30–40) | ~$90–115 | Only if laptop-as-aggregator becomes inconvenient; Cognitum Seed ($257) is **not** needed |

## Contingency (only if a gate fails — do not buy upfront)

| Trigger | Buy | Price anchor |
|---|---|---|
| G2 presence fails, ESPectre clean | LD2410 mmWave module + ESP32-C3 board (ESPHome) | module ~$2.50 (AliExpress), C3 ~$5 |
| G3 breathing fails | Seeed MR60BHA2 kit (ESPHome, vitals ≤1.5 m still) | $22.90–24.90 |
| Need buy-and-forget presence | Aqara FP2 / FP300 | $83 / $50 (closed products, see pivot runbook) |

## Warnings (learned from research — cheap mistakes to avoid)

- **Variant matters:** listing must say 8 MB flash. Avoid **N16R8**
  variants for the RuView firmware build (open upstream `sendto ENOMEM`
  issue #1764 on S3 N16R8); N8R2/N8R8 preferred.
- **Avoid compact boards** (ESP32-S3-Zero, SuperMini): docs warn the radio
  runs hot with modem-sleep off + DSP. Full-size DevKitC-1.
- **Avoid ESP32-C6 for v1** despite $6–10 price: open CSI-stall / 0-byte
  firmware issues (#1941/#1384).
- **Data cables only.** A charge-only USB-C cable is the #1 silent failure.
- DigiKey's ESP32-S3-DEVKITC-1-N8R2 listing currently shows
  "no longer manufactured" — Amazon/AliExpress/Seeed-store clones at the
  prices above are the realistic supply; verify flash size in the listing
  title before checkout.

## Supplier playbook

- Amazon: fastest, easy returns (bad board = swap, not RMA saga).
- AliExpress: cheapest (~$9), 2+ weeks — order Tier 1 there only if timing
  doesn't matter.
- Seeed official store: XIAO ESP32S3 direct, US warehouse stock noted.
- DigiKey/Mouser: precise part numbers, slower pricier shipping — overkill
  for dev boards at this price.
