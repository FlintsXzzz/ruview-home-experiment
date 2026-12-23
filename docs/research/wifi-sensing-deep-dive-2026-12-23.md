---
title: WiFi sensing deep dive (2026-12-23)
tags: [research, wifi-sensing, csi, rssi, densepose, benchmarks]
sourceRefs:
  - https://arxiv.org/abs/2301.00250
  - https://arxiv.org/pdf/1907.03994
  - https://arxiv.org/pdf/2302.00992
  - https://standards.ieee.org/ieee/802.11bf/11574/
lastReviewed: 2026-12-23
---

# WiFi sensing: what the research actually establishes

A primary-source sweep of the repo's topics - RSSI vs CSI, presence, breathing,
pose/DensePose, datasets, standards. Numbers below are from the cited papers;
star counts and vendor claims are deliberately absent.

## 0. Summary

WiFi sensing measures how bodies perturb multipath. Two physically distinct
tiers exist: **RSSI** (one scalar per AP, coarse, on every device) and **CSI**
(per-subcarrier amplitude + phase, far richer, only on NICs/drivers that expose
it). The literature is strong on presence/motion/breathing with CSI, weak on
pose and cross-environment generalization, and the exchange is now standardized
(IEEE 802.11bf-2025).

## 1. The physics floor

- Wavelength: **12.5 cm** at 2.4 GHz, 6 cm at 5 GHz. A 5 mm chest breath changes
  the round-trip path ~1 cm → ~0.5 rad phase at 2.4 GHz: visible to CSI phase,
  usually below RSSI's ~1 dB quantization.
- Range resolution `c/2B`: **7.5 m at 20 MHz**, 1.9 m at 80 MHz, 0.94 m at
  160 MHz. A room is one range bin at 20 MHz; imaging/counting/3D need GHz
  bandwidth (radar), not a WiFi channel.
- First Fresnel zone radius at a 5 m link midpoint: `√(λd/4) ≈ 0.40 m` at
  2.4 GHz - movement inside that tube matters most.
- Doppler `f_d = 2v/λ`: walking at 1 m/s is **16 Hz** at 2.4 GHz, limb motion
  50-80 Hz. The popular "0.15-4 Hz human motion band" describes gross body
  sway, not limbs.
- Nyquist: a 2.5 Hz RSSI stream observes ≤1.25 Hz - enough for breathing
  (0.1-0.5 Hz), never for heart rate (0.8-2 Hz). See `scripts/nyquist.py` and
  `docs/physics.md`.

## 2. RSSI tier

- **Natarajan et al., IEEE TIM 2023** ([DOI](https://doi.org/10.1109/tim.2023.3272374)):
  COTS laptop/phone/ESP32 receivers in two homes; RSSI features reached
  **99.7% CV accuracy LoS and 97.8% through a wall** for motion detection; CSI
  features improved non-LoS cases.
- **DeMan, IEEE JSAC 2015** ([DOI](https://doi.org/10.1109/jsac.2015.2430294)):
  with Intel 5300 CSI, moving-human detection reached **TP 94.07% / TN
  98.55%**; amplitude-only lost ~2%/5%; a naive variance baseline scored only
  **81.48% / 78.04%** - feature design matters as much as modality.
- **Sensors 2016** ([PMC4813882](https://pmc.ncbi.nlm.nih.gov/articles/PMC4813882/)):
  1 dB RSSI quantization, ~8 m range, sensitivity concentrated on the LoS;
  >50 cm off-LoS, movement disappears into quantization.
- **WiRSSI, npj Wireless Technology 2026**
  ([DOI](https://doi.org/10.1038/s44459-026-00053-y)): argues RSSI is an
  energy-domain observable of CSI power that still preserves Doppler/AoA/delay
  cues with a multi-antenna receiver.

**Repo tie-in:** `scripts/rssi_compare.py` tests exactly this on identical rows;
Wraith's default 0.4 s interval (2.5 Hz) supports breathing-band but not
credible heart-rate claims.

## 3. CSI tier

- CSI needs specific NIC/driver stacks: Intel 5300 (CSI Tool), Atheros (Atheros
  CSI Tool), Nexmon on Broadcom (`bcm43455c0` on Raspberry Pi 3B+/4B/5,
  `bcm4339`, `bcm4358`, `bcm4366c0`), PicoScenes, ESP32. Ordinary
  Windows/macOS laptops expose no CSI.
- **IEEE 802.11bf-2025**, published **26 Sep 2025**
  ([IEEE SA](https://standards.ieee.org/ieee/802.11bf/11574/)): the first ISAC
  amendment - stations advertise sensing capability and exchange sensing
  measurements. Commodity CSI access should improve because of it.
- **BE-CSI (2026)** ([DOI](https://doi.org/10.1145/3831662.3844167)): 320 MHz CSI
  on commodity Wi-Fi 7 devices - the frontier is moving.
- **Cominelli, Gringoli, Restuccia, "Exposing the CSI"**
  ([arXiv 2302.00992](https://arxiv.org/pdf/2302.00992)): 80 GB Wi-Fi 6 CSI
  dataset, 3 people × 3 environments × 12 activities; MIMO and spectral
  resolution may matter more than raw bandwidth, and environment-independent
  sensing remains unsolved.

## 4. Presence vs motion

Motion is easy; presence is hard - a sitting person looks empty to a motion
heuristic. Upstream RuView's own tracker documented 99.6% "present" in an empty
room (#2522), presence at chance under controls (#1440) and a head that never
outputs "absent" (#1521). ESPectre's docs say it detects motion and cannot
prove a room empty - the correct baseline for a control arm. This repo's G2
gate separates empty-room false-present from walk-in detection for exactly
that reason.

## 5. Breathing and vitals

- **FarSense (Zeng et al., [arXiv 1907.03994](https://arxiv.org/pdf/1907.03994))**:
  Intel 5300, 5.24 GHz, 100 packets/s, two RX antennas, CSI ratio to cancel
  radio-chain phase noise; **197 hours, 12 subjects**, ground truth from a
  commercial respiration belt (not a metronome). It kept >95% detection around
  5 m where HRD and FullBreathe failed.
- Breathing has a ~5× larger displacement than heart motion and lives below
  0.5 Hz, which is why it is the realistic CSI vital sign and HR is not.
  G3's MAE ≤ 2 brpm against paced breathing is a fair bar.

## 6. Pose / "WiFi DensePose"

- **DensePose From WiFi** ([arXiv 2301.00250](https://arxiv.org/abs/2301.00250)):
  100 Hz CSI, 16 layouts, **pseudo ground truth from a COCO RGB model** (not
  human labels). Same-layout: AP@50 **87.2**, AP@75 **44.6**, dense-pose GPS AP
  **45.3**. Cross-layout generalization degrades sharply.
- **MM-Fi (NeurIPS 2023)**: the same multi-modal benchmark concludes WiFi CSI,
  because of its resolution limit, is the **worst modality for 3D pose** vs
  RGB, LiDAR and mmWave.
- **WiFi vs 76-80 GHz radar activity recognition (RadarConf 2024)**: 7
  activities, 5 subjects, 700 samples → **WiFi 65.09% vs radar 97.78%**.
- RuView's live pose was audited at **3.0% PCK@20 with `confidence=0`**.

"WiFi DensePose" is a fixed-layout research demo with pseudo-labels, not a home
capability. The honest version of this track is dataset replay scored with
MPJPE/PA-MPJPE - now supported by `scripts/evaluate_pose.py` and tagged
`benchmark`-tier.

## 7. Datasets for hardware-free work

- **MM-Fi** - multi-modal, WiFi CSI via Atheros, 40 subjects, 27 activities, ~100 Hz.
- **Exposing the CSI** - 80 GB Wi-Fi 6 CSI.
- **Widar** family, **UT-HAR**, **SignFi** - gestures/activity.
- Your own JSONL replay rows (`scope.py` / `csi_receiver.py --replay`).

`scripts/datasets.py` imports portable exports of these into the repo's
canonical rows; see `docs/datasets.md` for per-dataset recipes and licenses.
Anything produced this way is `[benchmark]`-tier at best - never `[measured]`
evidence about your room.

## 8. Standards and privacy

802.11bf-2025 makes sensing a first-class WLAN function. The privacy gap is
real: 802.11bi-2026 encrypts only the join exchange (per this repo's landscape
doc), leaving room-describing beamforming feedback observable, and carrier
terms can disclose motion data under legal process. Through-wall presence is
occupancy sensing even without a camera; household consent is the baseline set
by `docs/privacy.md`.

## 9. Still unresolved in the field

1. Cross-environment generalization.
2. Pose from CSI at usable accuracy.
3. Vital signs beyond breathing with independent validation.
4. Commercial viability (retail WiFi sensing products largely failed; ISP-
   bundled versions persist).
5. Whether 802.11bf will give laptops real CSI.

## 10. What this repo can run next (host-only)

1. Replay a public CSI export through `csi_receiver.py` → `scope.py` → Wraith
   CSI analytics; log it as `[benchmark]`.
2. Publish the RSSI-vs-CSI A/B (`rssi_compare.py`) on any recorded CSI.
3. Refuse any breathing/HR claim the sample rate cannot support
   (`scripts/nyquist.py`, `evaluate_g3.py --fs`).
4. Quote `c/2B`, Fresnel and Nyquist numbers in every capability doc
   (`docs/physics.md`).
5. Reproduce DensePose-from-WiFi on its own data and report the cross-layout
   number, which is the one that matters.
