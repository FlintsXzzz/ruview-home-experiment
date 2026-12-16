---
title: Wi-Fi sensing video corpus — 24-video analysis (2026-12-14)
tags: [source, wifi-csi, ruview, privacy, fact-check]
sourceRefs:
  - https://github.com/ruvnet/RuView
  - https://arxiv.org/abs/2301.00250
  - https://standards.ieee.org/ieee/802.11bf/11574/
lastReviewed: 2026-12-14
---

# Wi-Fi sensing video corpus

**Corpus:** 24 unique YouTube videos from user-supplied links after dedup —
**14 Shorts, 10 long-form**. Recurring themes: Wi-Fi sensing, ESP32, CSI, AI,
RuView, camera-free presence detection, body-activity monitoring, privacy risk.

**Two exceptions worth remembering:** one video is about Synthetic Aperture
Radar (SAR), not Wi-Fi at all; one has a title/description that does not match
its transcript (baseball-card description over Wi-Fi audio).

**Completeness caveats (from the analysis itself):** one Short has no public
transcript, another has only non-substantive auto-captions, so both were
summarized from their descriptions; comment data is the *top comments page
where available*, not all comments or replies. Comment themes are audience
perception, not scientific evidence.

## The mechanism everyone starts from

Router emits radio; waves reflect off walls/furniture/bodies; movement changes
amplitude and phase per subcarrier; those changes are recorded as CSI; DSP plus
ML interpret them. Espressif documents CSI capture and its API in the ESP-IDF
programming guide — the *measurement* layer is real and documented.

| Information | Researched capability |
|---|---|
| Presence detection | is anyone there |
| Motion detection | is something moving |
| Respiration | breathing rate estimate |
| Heart rate | pulse estimate |
| Fall detection | fall indication |
| Localization | position estimate |
| Human pose | body-part positions |
| Multi-person tracking | distinguish several people |

Detecting motion does **not** imply producing an accurate image of a body.

## Fact-check: what is actually demonstrated

| Capability | Evidence strength | What it means |
|---|---|---|
| Presence / motion | **Strong foundation** | CSI-backed, demonstrated in several experiments |
| Respiration / heart rate | **Limited** | Plausible from tiny signal variation; depends on sensor quality, subject stillness, noise, calibration, room |
| 17-keypoint pose | **Not validated** | Concept proven in research; live RuView must not be equated with mature camera pose estimation |
| Identity via Wi-Fi biometrics | **Research only** | Signal-signature research exists; not a universal "identify anyone" capability |
| Fall detection | **Needs testing** | Attractive for elder monitoring; not a sole safety system before independent validation |

Key primary sources cited: **DensePose From WiFi** (CMU, arXiv 2301.00250) for
Wi-Fi pose estimation, and **IEEE 802.11bf-2025** (published 2025-09-26) for
WLAN sensing standardization. The standard's existence does **not** mean
existing routers can see people — implementation still depends on chipset,
firmware and vendor support.

Also in the corpus: AP's 2015 documentation of MIT work on identifying
silhouettes, motion and position behind walls — the foundation predates 2026.

## RuView specifically

| Aspect | State per the analysis |
|---|---|
| Docker simulation | available |
| ESP32-S3 CSI capture | available |
| CSI signal processing | available |
| Presence + motion detection | supported |
| Multi-node sensing | documented |
| Vital-sign estimation | still needs real-condition testing |
| Live 17-keypoint pose | not validated |
| 92.9% PCK@20 accuracy claim | **withdrawn** |

The withdrawal is the sharpest finding in the corpus: re-evaluation showed a
model emitting a **constant pose** scored 100% under the same evaluation
protocol, so the number measured a broken metric rather than the system.
Simulation mode uses synthetic data; real CSI requires compatible hardware and
correct receive configuration. See [[entities/ruview-upstream]] for how this
reconciles (or fails to) with the repo's 82.69% MM-Fi and 3.0% live figures.

## Video-level notes

**Engineering-relevant long-form (the ones that matter):**

1. **RuView: WiFi Sensing in Practice** (CLI Stack, 13:43) — architecture, Rust
   services, ESP32 firmware, legacy Python reference, Docker, API, dashboard.
   Its core contribution is the three-condition distinction: *simulation*
   (synthetic data), *live CSI* (real radio input), *model validation* (tested
   against independent ground truth). A successful Docker run is not evidence
   of detection; a matching hash only proves synthetic-input reproducibility.
   Covers API auth, UDP and network limits.
2. **The Secret Surveillance System in Your WiFi** (Cyb3rMaddy) — single-ESP32
   experiment, creator admits instability from having only one node; discusses
   hospital, elder-care, hotel, border-control uses.
3. **Open-source Project Turns WiFi Into a Radar** (AI Fusion) — best technical
   walkthrough: ESP32-S3, CSI processing, filtering, room baseline,
   multi-sensor fusion, 17-point pose. Quotes the 92.9% figure, which is why
   the withdrawal matters.
4. **ESP-CSI: Transforming Wi-Fi into a Sensing Platform** (Espressif, official)
   — CSI on ESP chips; demo uses 1 transmitter + 8 receivers to localize a
   drone; covers pilot signals, obstruction effects, fine-motion sensitivity,
   edge processing.
5. **Turn ANY WiFi Into A Secret Radar (ESP32)** (Repo_AI_Review) — claims
   hidden-weapon detection, clinical capability, rubble victim search; none
   validated. The narration itself concedes calibration, noise and compute
   limits.
6. **Seeing Through Walls Using Nothing but Wi-Fi** (The Action Lab, 13:05) —
   most credible hands-on demo: ESP32-S3 + modified RuView firmware +
   modified RavenScope; shows signal change on movement, small motion, and
   movement in the next room; explains RSSI is coarser than CSI and that pose
   needs far more training data.

**Broader-context long-form:** Bilawal Sidhu's three videos (Wi-Fi from motion
→ pose → identity, tied to smart home / defense / radio-emission mapping;
then mmWave radar and consumer AI biometrics, including a contested
intelligence-operations story that must not be treated as confirmed fact; then
satellite SAR/InSAR — a different modality entirely).

**Shorts (14)** split into concept explainers (NanangMrk's ESP32-S3 RuView
experiment, which honestly shows the body visualization still inaccurate;
Speedify's commercial-router vs research-imaging distinction; Circuit Magic;
SHASHWAT MISHRA, no transcript; Science Mind Bangla, description only; Tech
Balloon on the CMU research and its privacy implications) and RuView
promotional/explainer shorts (Git Hype, Ozzoy Bits, Next Horizon, NiyiTech
connecting DensePose to Wi-Fi pose, AI Fusion, Billy Coder's "$9 ESP32",
Tech.Explain's two-ESP32 CSI demo, Enlightened View's mismatched-metadata
podcast clip). Shorts are mostly intros; several use promotional language and
present no performance testing.

## Audience reaction (top comments only)

- **NanangMrk (622 comments)** — creator overclaiming, need for multiple
  ESP32s, gap between a signal graph that visibly changes and a body
  visualization that is not accurate; interest in IoT, VR tracking, elder care.
  Technical commenters explicitly argue for multi-node fusion, not one board.
- **Speedify (105)** — routers as surveillance devices, comparison with radar
  and interferometry, skepticism toward motion-detection marketing.
- **NiyiTech (25)** — the useful comments come from people who tried it:
  CSI instability, simulation standing in for real input, skeleton suspected
  to be a placeholder. A long comment argues you must collect data and train in
  your own environment.
- **Privacy-heavy threads** — AI Can See Without Cameras (1,344), This
  Satellite Revealed… (838), Seeing Through Walls… (779), plus smaller ones:
  biometric misuse, insurance discrimination, military surveillance, Faraday
  cages, the neighbor's Wi-Fi sensing your house.

Pattern: audiences find it fascinating but critical on exactly two axes —
**is the demo actually accurate**, and **who gets to see the data**.

## Three modalities that must not be merged

| Family | Basis | Examples |
|---|---|---|
| Wi-Fi CSI sensing | Wi-Fi signal characteristics | RuView, ESP-CSI, DensePose From WiFi |
| Millimeter-wave radar | higher-frequency radar | 24 / 60 / 77 GHz modules |
| Satellite SAR | radar from orbit | Sentinel-1, InSAR |

All electromagnetic sensing; different hardware, frequency, algorithms, scale,
capability.

## Conclusions carried into this wiki

1. Wi-Fi is not only a communications medium — the radio carries information
   about the space it propagated through.
2. AI turns signal data into interpretable information, but only with correct
   DSP, calibration, training data and model.
3. RuView is genuinely interesting; **do not be fooled by the visualization**.
   A moving skeleton is not proof of accurate body identification.
4. Privacy is a first-order problem: no camera does not mean no surveillance —
   position, activity, sleep patterns and biometrics remain sensitive personal
   data.
5. The application upside is real: smart home, camera-free elder monitoring,
   industrial safety, HCI, IoT/edge AI, wireless-sensing research.

Editorial score given by the analysis: **8.5/10** as learning material
(innovation 9.5, AI/IoT relevance 9.5, research potential 9, demo quality 8,
technical validation 6, security/privacy coverage 9) — an editorial judgement
about the material's usefulness, not an objective rating.

The analysis's own bottom line, adopted here: the valuable idea is not "seeing
through walls" but **turning a communications signal into an environmental
sensor with AI** — which is exactly what [[concepts/verification-gates]] is
built to test honestly, and why [[concepts/evidence-tiers]] refuses to let a
demo graduate to `[measured]`.

What survives this corpus as buildable work — and what does not — is triaged in
[[concepts/implementable-backlog]].
