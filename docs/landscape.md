# Landscape: RuView vs everything else (adopted from 2026-12-14 research)

Distilled from the owner's FOSS and closed-source research reports
(maintained locally, not vendored here). Evidence tiers: **[measured]**
real hardware + artifact · **[heuristic]** DSP rule, accuracy unvalidated ·
**[benchmark]** public-dataset, author-run · **[synthetic]** simulator-only ·
**[stub]** documented, not implemented. Vendor numbers are claims.

## Comparison matrix

| Project | Modality | License / model | Senses (tier) | HA | Maturity |
|---|---|---|---|---|---|
| **RuView** (this project tests it) | WiFi CSI, ESP32 mesh | MIT + Cognitum Seed $257 presale | presence/motion [heuristic]; breathing [heuristic]; pose live [stub, 3% PCK]; MM-Fi pose [benchmark 82.69%] | MQTT (server) | Very active, beta, evidence contested |
| **Wraith** (this repo, no-hardware lane) | WiFi RSSI everywhere + any genuine CSI (laptop NIC, file, UDP) | MIT, stdlib only | presence/motion [heuristic]; breathing band [heuristic, CSI only]; pose/HR/imaging locked | MQTT discovery | New; G2 empty half measured PASS, rest unvalidated |
| **ESPectre** | WiFi CSI, ESP32 | GPL-3.0 (+commercial) | motion [measured: dataset+CI]; presence inferred | ESPHome/MQTT/Matter native | Mature FOSS baseline; motion-only by design |
| **esp-csi** (Espressif) | WiFi CSI capture | Apache-2.0 | raw CSI + presence demo [measured] | via ESPectre glue | Vendor-maintained |
| **CSIKit / ESP32-CSI-Tool** | CSI parse/capture | MIT | data plumbing [measured] | n/a | Maintained / stable-sleepy |
| **Bermuda** | BLE trilateration | MIT | room presence [measured] — needs phone/tag | Native HACS | Mature, very active |
| **ESPresense** | BLE RSSI | AGPL-3.0 | room positioning [measured] — needs tag/phone | MQTT companion | Mature |
| **ESPHome LD2410/LD2450** | mmWave 24 GHz | ESPHome core | presence/still/moving, zones [measured] | First-class | De-facto budget path |
| **Aqara FP2** | mmWave 60 GHz (closed product) | proprietary HW | still-presence, 30 zones, ≤5 people [measured]; fall [claim] | HomeKit Controller | Shipping consumer product, $83 |
| **Origin AI → ADT / Comcast+Eognitive** | WiFi CSI in gateways | proprietary, ISP-bundled | motion/presence [measured at carrier scale] | no (ISP app) | Origin acquired $170M (Feb 2026); retail attempts dead |
| **PicoScenes** | CSI middleware (NIC/SDR) | free COTS / Pro $1,500 (SDR) | measurement [measured] | n/a | Research standard, no sensing product |
| **Seeed MR60BHA2** | mmWave 60 GHz kit | no license (components) | breathing/HR ≤1.5 m still [claim+demo] | ESPHome | Cheap vitals comparator |
| **Withings Sleep Analyzer** | under-mattress (not RF) | proprietary + cloud | sleep/HR/RR [measured, CE screen EU] | cloud-push only | Mainstream validated sleep |

## Lessons adopted into this project

1. **Motion ≠ occupancy** (ESPectre's honesty; Plume's failure). This repo's
   G2 gate separates empty-room false-present from walk-in detection, and
   scores a perturbation (fan/microwave) window the ISP products skip.
2. **Retail WiFi sensing failed commercially** (Linksys Aware dead 2024,
   Plume Sense winding down 2026) while ISP-bundled motion thrives —
   value must be proven locally, which is the point of the gates.
3. **Local + opt-in is the trust differentiator.** 802.11bf-2025 (Sep 2025)
   standardized measurement exchange but rejected privacy protections in
   drafting; the follow-up 802.11bi-2026 (Oct 2026) encrypts only the join
   exchange, leaving room-describing beamforming feedback on-air; carrier
   terms disclose motion data under legal process. This project is
   local-only by construction — see docs/privacy.md.
4. **Stars ≠ evidence.** Weight datasets, tests and reproductions above
   popularity in this niche (multiple 100k★-class claims here are
   [benchmark]/[stub], while 9.9k★ ESPectre ships datasets and CI).
5. **Vendor accuracy = claim until measured.** Hence evidence tiers on
   every capability statement in this repo, and no medical/safety use.

## Update 2026-12-15: standards, surveys, and the mapping ceiling

[`research/wifi-sensing-spatial-mapping-2026-12-15.md`](research/wifi-sensing-spatial-mapping-2026-12-15.md)
adds what this matrix does not cover: 802.11bf-2025 / 802.11bi-2026 status
(sensing standardized; the privacy patch fixes identity, not the room leak),
the two 2026 surveys that back "unsafe to rely on" at literature scale, a
decomposition of "spatial mapping" into presence ▸ 2D localization ▸ pose ▸
3D reconstruction, and the bandwidth argument (20 MHz → 7.5 m range
resolution) for why room mapping is out of scope by physics. No gate changes.
