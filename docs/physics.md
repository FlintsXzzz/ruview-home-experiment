# Physics of WiFi sensing: what the radio can and cannot see

Every capability claim in this repo is bounded by five numbers. This page
collects them so "locked" tiers have a reason, not a vibe.

## 1. Wavelength sets the sensitivity

`λ = c / f`

| Band | λ | What a 1 cm path change does |
|---|---|---|
| 2.4 GHz | 12.5 cm | `2π·2·0.01/0.125 ≈ 0.5 rad` of phase |
| 5 GHz | 6.0 cm | ≈ 1.0 rad |
| 6 GHz | 5.0 cm | ≈ 1.25 rad |

A breath moves the chest ~5 mm, so the round-trip path changes ~1 cm. That is
~0.5 rad at 2.4 GHz: detectable with CSI phase, **invisible in RSSI**, whose
typical quantization is 1 dB ([Sensors 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4813882/)).
Heart rate is a smaller displacement still, which is why it stays locked.

## 2. Bandwidth sets range resolution

`Δr = c / 2B` - you cannot localize better than this, no matter the algorithm.

| Bandwidth | Resolution |
|---|---|
| 20 MHz | **7.5 m** |
| 40 MHz | 3.75 m |
| 80 MHz | 1.87 m |
| 160 MHz | 0.94 m |
| 320 MHz (Wi-Fi 7) | 0.47 m |

A room is one range bin at 20 MHz. That is why "through-wall imaging",
person counting and 3D reconstruction are out of scope: they need centimetre
resolution, which needs GHz of bandwidth (radar), not a WiFi channel.

## 3. Fresnel zones set what obstructs the path

The first Fresnel zone radius at the midpoint of a link of length `d` is
`r = √(λ·d/4)` for a midpoint. At 2.4 GHz with a 5 m link:
**r ≈ 0.40 m**. Anything moving inside that ~40 cm tube around the
laptop↔AP line modulates the received signal strongly; movement outside it
contributes much less. This is the physical reason detection is strongest
when a body crosses the line of sight.

## 4. Doppler tells you how fast, and how fast is "motion"

`f_d = 2v/λ` (monostatic geometry).

| Motion | Speed | Doppler at 2.4 GHz |
|---|---|---|
| Breathing / sway | few cm/s | 0.1-0.5 Hz |
| Walking body | 1 m/s | **16 Hz** |
| Arm swing | 3-5 m/s | 50-80 Hz |

So the "0.15-4 Hz human motion band" used by radar UIs describes gross body
displacement, not limb motion. CSI at 100 Hz can see walking Doppler; RSSI at
2.5 Hz aliases it. Lower `--interval` (higher fs) is the only honest way to
widen the observable band, and the Nyquist guard (`scripts/nyquist.py`)
refuses claims beyond it.

## 5. Sampling sets the spectral ceiling

`fs > 2·f_max` for any claim about `f_max`.

| Source | Typical fs | Nyquist | Breathing (0.1-0.5 Hz) | Heart (0.8-2 Hz) |
|---|---|---|---|---|
| RSSI poll | 1-10 Hz | 0.5-5 Hz | marginal | usually **impossible** |
| Laptop/ESP32 CSI | 20-100 Hz | 10-50 Hz | yes | possible in principle, SNR-limited |
| Intel 5300 CSI | 100+ Hz | 50+ Hz | yes | research-grade only |

`scripts/nyquist.py --fs N` prints this verdict, and `evaluate_g3.py --fs N`
fails a breathing gate whose band exceeds Nyquist.

## 6. Antennas set bearing

One antenna has **no angle information**. Angle needs an array and aperture:
`sin θ ≈ λ/d`. With two antennas 6 cm apart at 2.4 GHz the ambiguity is huge;
that is why Wraith's left/center/right meter is labelled a coarse relative
sector, not angle of arrival.

## 7. Subcarriers are your free diversity

20 MHz 802.11n carries 56 CSI tones (52 data + 4 pilots); 40 MHz 114; 80 MHz
242. Each subcarrier fades independently, which is exactly why selecting the
most motion-sensitive ones (WiDance-style variance ratio) helps - and why a
single mean over all subcarriers can cancel a phase-rotated ripple to zero.

## Bottom line for this repo

| Claim | Supported by physics? |
|---|---|
| Presence / motion near the link | yes (RSSI or CSI) |
| Coarse through-wall motion | yes, for thin interior walls |
| Breathing band with CSI, long window | yes, heuristic, SNR-limited |
| Heart rate | only with high-rate CSI and validation - locked |
| Pose / skeleton | needs ML + datasets, and even then degrades cross-layout |
| Imaging / counting / identity | no (range resolution, aperture) |

Sources: MM-Fi (NeurIPS 2023), FarSense (arXiv 1907.03994), DensePose From
WiFi (arXiv 2301.00250), Exposing the CSI (arXiv 2302.00992), IEEE
802.11bf-2025, and the RSSI quantization measurement in Sensors 2016
(PMC4813882).
