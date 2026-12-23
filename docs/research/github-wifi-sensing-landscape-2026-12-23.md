---
title: GitHub WiFi-sensing landscape (2026-12-23)
tags: [research, landscape, wifi-sensing, csi, rssi, ecosystem]
sourceRefs: [docs/landscape.md, docs/ECOSYSTEM.md, docs/wraith.md]
lastReviewed: 2026-12-23
---

# Universal GitHub survey: the WiFi-sensing ecosystem

**Method:** star-sorted GitHub repository searches across 12 topic clusters,
with metadata (stars, language, last push) from the search API. Snapshot
2026-12-23. Star-sorted search is biased toward the popular end and is not
exhaustive; counts drift. This page records the survey the way a photo records
a room: useful, not authoritative.

## 1. Indexes and awesome lists

| Repo | ★ | What |
|---|---|---|
| NTUMARS/Awesome-WiFi-CSI-Sensing | 1,175 | Papers and resources index |
| wuzhiguocarter/Awesome-WiFi-CSI-Research | 318 | Research collaboration list |
| wisensehub/wisensehub.github.io | 93 | Dataset catalog and standardization toolkit |

## 2. CSI capture and parsing (the hardware layer)

| Repo | ★ | Platform |
|---|---|---|
| espressif/esp-csi | 1,839 | ESP32 (vendor) |
| StevenMHernandez/ESP32-CSI-Tool | 598 | ESP32 |
| seemoo-lab/nexmon_csi | 492 | Broadcom NICs (Pi, Nexus, ASUS) |
| dhalperi/linux-80211n-csitool-supplementary | 222 | Intel 5300 (original) |
| xieyaxiongfly/Atheros-CSI-Tool | 157 | Atheros NICs |
| spanev/linux-80211n-csitool | 83 | Intel 5300, maintained fork |

The only true "no extra hardware" CSI paths are Nexmon on a supported Broadcom
chip, Intel 5300 and Atheros - all in the laptop's own NIC, and all Linux-era
drivers. Wraith reads Nexmon pcap captures offline (`--csi-nexmon`).

## 3. End-to-end apps and frameworks

| Repo | ★ | What |
|---|---|---|
| ruvnet/RuView | 110,000 | Sensing platform, firmware, dashboard |
| MaliosDark/wifi-3d-fusion | 1,779 | CSI → 3D pose/fusion viewer |
| G4lile0/Heimdall-WiFi-Radar | 580 | ESP8266 radar |
| andrisgauracs/wifi-sensing-kit | 234 | ESP32-S3 activity recognition teaching kit |
| joelewis012/CSIght | 188 | CSI radar for Flipper Zero + ESP32 |
| Zeloksa/Cardputer-ADV-CSI-Radar | 167 | Cardputer CSI radar |
| kyleyct/wifi-densepose-elderly | 72 | CSI fall detection |

## 4. Datasets and benchmarks

MM-Fi (`ybhbingo/MMFi_dataset`), the wisensehub catalog, CSI-Bench
(`guozhen-jenn-zhu/CSI-Bench…`, 85★), plus UT-HAR, SignFi, Widar and the 80 GB
*Exposing the CSI* release.

## 5. ML research code

Retsediv/WIFI_CSI_based_HAR (215★, active 2026) · NTU-AIoT-Lab/EfficientFi
(44★) · jyoonlee/GCU_WifiSensing (44★) · aiot-lab/RFBoost (31★) ·
geekfeiw/wifiperson (183★, Person-in-WiFi code/tools) ·
aiotgroup/Person-in-WiFi-3D-repo (139★) · CarmenQing/VST-Pose (8★).

## 6. Home / presence / integrations

The thinnest category. The best RSSI-presence repos have **0–3★**
(`rodzyn/wifi-presence-detection`, `mubashirmomin/wifi-human-presence-detection`,
`Nur2424/wifi-presence-detection`). Real Home Assistant presence is dominated
by BLE (Bermuda, ESPresense) or mmWave (LD2410), not WiFi sensing. The RuView
lineage now has plugins (`openclaw-ruview-presence`, 59★).

## 7. Patterns

- **Hardware gravity:** stars concentrate on ESP32 and specific-NIC capture.
  The "no extra hardware, laptop-only" niche is nearly empty.
- **Stack split:** C/C++ for capture, Python/Jupyter for ML, TypeScript/HTML
  for UIs.
- **Awesome lists outrank working tools** - a research-heavy field with few
  shipping products.
- **Vitals barely exist standalone** ("wifi vital signs" → one 0★ repo); they
  live inside larger CSI projects or multimodal datasets.
- **Dataset standardization is the frontier** (wisensehub, CSI-Bench), not new
  hardware.
- **RuView is the only mass-market entry**, and it spawns forks, plugins and
  audits.

## 8. Prior-art matrix (compact)

| Project | Modality / hardware | Honest relation |
|---|---|---|
| RuView | WiFi CSI, ESP32 mesh | The big sibling; claims contested upstream |
| ESPectre | ESP32 CSI | Motion-only baseline; strong engineering docs |
| wifi-3d-fusion | CSI (Nexmon/ESP32) | 3D pose research |
| CSIght | Flipper Zero + ESP32 | Handheld CSI radar |
| ESP32-CSI-Tool | ESP32 | Capture plumbing |
| Nexmon CSI / Intel 5300 / Atheros | specific laptop NICs | The only genuine no-extra-hardware CSI |
| **Wraith (this repo)** | laptop RSSI + any genuine CSI | No extra hardware; evidence-tiered; no hardware evidence yet |

## 9. Where this repo fits

`wraith-wifi-sensing` sits in the nearly-empty intersection of *no extra
hardware* + *laptop WiFi* + *honest evidence tiers*. The closest neighbours are
RuView (huge, hardware CSI), ESPectre (ESP32) and 0–3★ RSSI presence scripts.
That is both an opportunity (little competition, a real gap) and a warning (no
community validation yet): the repo is a good evidence machine without a
measured hardware result.
