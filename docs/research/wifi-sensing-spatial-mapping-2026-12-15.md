# Deep research: WiFi sensing & spatial mapping (2026-12-15)

Scope: what WiFi sensing and "spatial mapping" actually deliver as of
December 2026, judged for this repo's decision needs (G1–G3 gates, pivot
runbook, privacy posture). Evidence tiers are the repo's own:
**[measured]** real hardware + artifact · **[heuristic]** DSP rule, accuracy
unvalidated · **[benchmark]** public dataset, author-run · **[synthetic]**
simulator only · **[stub]** documented, not implemented · **claim** = vendor
or author statement, not reproduced here.

This report supersedes nothing; it extends
[`docs/landscape.md`](../landscape.md) (2026-12-14) with the standards layer,
the 2026 literature consensus, and a physics ceiling for "mapping".

---

## 1. TL;DR for this experiment

1. **Presence/motion over WiFi CSI is now a shipping product class, not a
   research question.** Comcast has run WiFi motion detection on Xfinity
   gateways since August 2026; Deutsche Telekom has field-tested it on
   Speedport routers. Sensing is also now standardized (802.11bf-2025).
2. **"Spatial mapping" is four different claims that get conflated**, and
   only the coarsest one is commodity-grade: presence ▸ device-free 2D
   localization ▸ pose/silhouette ▸ 3D reconstruction. The last two are
   research artifacts on public datasets, with custom antenna arrays or
   multi-GHz bandwidth — not reachable from 3× ESP32-S3 at 20 MHz.
3. **The 2026 peer-reviewed literature backs this repo's verdict** ("safe to
   experiment, unsafe to rely on") at literature scale, not just via upstream
   issues: a *Comput. Commun.* survey finds only a limited fraction of CSI
   papers are possibly reproducible, and an *IEEE COMST* survey attributes
   cross-environment failures to domain shift. Both are cited below.
4. **802.11bi-2026 does not fix what a neighbor can see.** It encrypts the
   join exchange (identity), not the channel measurements that describe the
   room. The privacy argument in [`docs/privacy.md`](../privacy.md) is
   strengthened, not weakened, by the new amendments.
5. **G1–G3 need no changes.** Nothing found in this sweep moves the physics
   or invalidates a gate. One *addition* is worth considering: a BFI
   (beamforming-feedback) capture arm as an alternative signal source if G2
   fails.

---

## 2. Standards layer (new since the 2026-12-14 landscape)

| Standard | Published | What it actually does |
|---|---|---|
| **IEEE 802.11bf-2025**, Amendment 4 "Enhancements for WLAN Sensing" | 26 Sep 2025 | Makes sensing a Wi-Fi function: an AP decides *which* stations are measured, *how often*, and receives their measurement reports. Covers sub-7 GHz and 60 GHz (DMG). [official status](https://www.ieee802.org/11/) · [std](https://doi.org/10.1109/IEEESTD.2025.11184214) |
| **IEEE 802.11bi-2026**, Amendment 5 "Enhanced Service with Privacy Protection" | 23 Oct 2026 | Encrypts the initial association exchange so a device's self-description can't re-identify it after MAC randomization. **Identity privacy only.** [std](https://standards.ieee.org/ieee/802.11bi/12331/) |

Key nuance, well documented by the Bern sensing group
([analysis](https://sensing-group.com/news/2026-11-09-wifi-standards-11bf-11bi)):

- During 802.11bf drafting, a **privacy-protection proposal was rejected**
  (LB272 comment resolution, 2023) because "the definition of sensing privacy
  is not clear"; the topic was deferred to 802.11bi.
- 802.11bi **changes how devices talk to each other, not what the radio
  signal reveals about a room.**
- A passive listener with one ordinary Wi-Fi card still sees: connected
  device counts, per-device talk/sleep timing, and — critically — the
  **beamforming feedback that describes the room** and changes when someone
  moves. See *Lend Me Your Beam* (NDSS 2025,
  [doi](https://doi.org/10.14722/ndss.2025.240005)) and *BFMSense* (NSDI 2024,
  [paper](https://www.usenix.org/conference/nsdi24/presentation/yi)).

**Consequence for this repo:** "the router can sense" is now the default
industry direction, and the measurement path (beamforming feedback) is
on-air plaintext on a large installed base. That is a stronger version of the
point `docs/privacy.md` already makes — worth a one-line citation update, not
a rewrite.

**What the standard does *not* give you:** no consumer API is known that lets
a third party read 802.11bf sensing reports, and 802.11bf conformance does
nothing for ESP32 CSI quality. Standardization is a *distribution* event, not
an *accuracy* event.

---

## 3. The 2026 literature consensus

Two surveys published in 2026 matter more than any individual paper, because
they aggregate the field:

1. **Wang et al., "A Survey on Wi-Fi Sensing Generalizability"**, IEEE
   Communications Surveys & Tutorials 2026 (arXiv
   [2503.08008](https://arxiv.org/abs/2503.08008), 200+ papers since 2015).
   Core finding: performance **degrades on new users, devices, and
   environments** due to domain shift. The mitigation menu (domain adaptation,
   meta-learning, metric learning, augmentation, cross-modal alignment,
   federated and continual learning) is exactly the list you need *because*
   the base models don't transfer. Also ships a dataset platform (SDP) and a
   [paper index](https://github.com/aiotgroup/awesome-wireless-sensing-generalization).
2. **Guarino, Carra, Cominelli, Gringoli, Lo Cigno, "A survey on CSI-based
   Wi-Fi sensing datasets and models with a focus on reproducibility"**,
   *Computer Communications* vol. 249, Mar 2026
   ([doi](https://doi.org/10.1016/j.comcom.2026.108021)-class record,
   [PDF](https://cris.unibo.it/bitstream/11585/1041733/3/1-s2.0-S0140366426000216-main.pdf)).
   Core finding: **"only a limited amount of proposals are potentially
   reproducible"** — most works lack essential experimental detail or public
   data. The authors screened papers specifically for whether a third party
   *could* rebuild the result.

**Read together:** the field's own reviews say (a) results don't generalize
across rooms/people/devices, and (b) most published results can't be rebuilt
anyway. This is the peer-reviewed version of what this repo learned from
upstream issue threads (#1440, #1521, #2522) — a much stronger citation for
the evidence-tier discipline in the README.

---

## 4. "Spatial mapping" decomposed — and the physics ceiling

Four distinct capabilities hide behind one phrase. Their costs differ by
orders of magnitude.

### 4.1 Presence / motion — commodity
Binary or occupancy-grade motion. Sensing works on **temporal variance** of
CSI amplitude, not on geometry. ESPectre is the credible FOSS baseline
(dataset + CI, [PERFORMANCE.md](https://github.com/francescopace/espectre/blob/main/PERFORMANCE.md)
showing v2.4.0 rows on ESP32-C6 at high accuracy — **author-run, claim**).
Comcast's Xfinity WiFi Motion has been live since Aug 2026 (opt-in, off by
default, motion only, with a legal-process disclosure clause on its support
page) — **claim of deployment scale**, not of accuracy.
→ This is what G2 tests. Nothing found changes the gate.

### 4.2 Device-free 2D localization — needs geometry or many links
You cannot get position from one link's amplitude. Two families:

- **Fingerprinting / learning**: map CSI to a grid cell. Breaks when furniture
  moves; the generalizability survey is essentially about this failure mode.
- **Radio tomographic imaging (RTI)**: a perimeter mesh of links; each body
  shadows some links, and a linear inverse problem reconstructs the "spatial
  loss field". RSSI-based RTI is the classic form; recent work feeds RTI
  images to CNNs (Sci. Rep. 2025,
  [paper](https://www.nature.com/articles/s41598-025-99694-2)). Known
  limitation: **sparse topologies degrade badly** (e.g. UCSC thesis on sparse
  device topologies). dRTI added directional antennas to sharpen it.
  For a home, RTI means 6–12 nodes *around the perimeter of the room* — a
  materially bigger rig than this project's 3 nodes.
- **Angle-based (AoA/AoD)** from multi-antenna arrays or beamforming feedback:
  see §4.3.

### 4.3 Pose / silhouette — research-grade, custom arrays
**BeamLens** (arXiv [2611.16185](https://arxiv.org/abs/2611.16185), Nov 2026)
is the current strong result and it is instructive *because of its hardware*:
90.16% activity recognition, **8.64 cm mean per-joint position error**, 70.64%
silhouette IoU — achieved with **BFI (beamforming feedback, no CSI driver
needed)** plus a **custom sparse physical antenna array** and a synthesized
uniform virtual array, two AP–STA links for complementary azimuth/elevation
views, and self-supervised cross-view learning. Author-run, one group,
unreproduced.
→ The message: the state of the art needs array geometry this project does
not have. RuView's live-pose stub (3.0% PCK@20, `confidence=0`) is not an
implementation bug alone; it's operating far below the hardware the strong
results assume.

### 4.4 3D reconstruction / "room mapping" — dataset demos
- Transformer over CSI amplitude+phase → **3D point clouds**, evaluated on
  MM-Fi (arXiv [2410.16303](https://arxiv.org/abs/2410.16303)): "strong
  potential", qualitative reconstruction, no independent reproduction.
- Depth images of *moving objects* from CSI (arXiv
  [2503.06458](https://www.alphaxiv.org/abs/2503.06458)).
- Cross-room passive tracking behind walls with joint trajectory + virtual
  transmitter estimation (arXiv [2609.34797](https://arxiv.org/abs/2609.34797)).
- Note the dataset: MM-Fi is the *same* MM-Fi behind RuView's 82.69% PCK@20
  benchmark. Benchmarks on MM-Fi cluster together and inherit its limits.

### 4.5 The physics ceiling (why 3× ESP32-S3 cannot map a room)

These are arithmetic, not opinion, and they should be quoted in any
"can we get position?" conversation:

| Bandwidth | Range resolution `c/2B` | Typical device |
|---|---|---|
| 20 MHz | **7.5 m** | ESP32 / ESP32-S3 (this project) |
| 40 MHz | 3.75 m | 802.11n 40 MHz |
| 80 MHz | 1.88 m | 802.11ac |
| 160 MHz | 0.94 m | 802.11ax |
| 2.16 GHz (60 GHz DMG) | **~7 cm** | 802.11ad/ay, 802.11bf DMG sensing |

- **Range resolution at 20 MHz is 7.5 m** — larger than the room. A single
  ESP32 link cannot resolve *where* along the path a disturbance is; it can
  only say *that* the channel changed. Localization therefore requires
  multi-link geometry (RTI/fusion) or angle estimation (arrays) — never
  "better DSP on the same two streams".
- **Aperture sets angular resolution.** One antenna (ESP32) has no angle
  information at all; `sin θ ≈ λ/d` with a 12.5 cm wavelength at 2.4 GHz
  needs an array of tens of cm for even coarse bearing.
- **Phase is the fragile part.** ESP32 CSI phase drifts with CFO/SFO and AGC
  steps; that is why ESPectre added **gain lock + baseline normalization**
  ([commit](https://github.com/francescopace/espectre/commit/4b5a05cfce72fd6b2d62c860190acc6303e533b6))
  and why amplitude-only pipelines are the norm. Breathing displaces the
  chest ~5 mm → ~0.5 rad (~29°) of phase at 2.4 GHz; detectable *if* the
  phase reference is stable, which on ESP32 it mostly isn't without work.
  This is the honest reason G3 is the hardest gate.

**Consequence:** treat "WiFi room mapping" as out of scope by physics, not by
effort. See `docs/scope.md` and the non-goals in the README. If a mapping
result is ever wanted, the credible routes are 60 GHz DMG sensing (802.11bf)
or mmWave — different hardware, different project.

---

## 5. Toolchain & hardware reality

| Path | What you get | Limits |
|---|---|---|
| **ESP32 + esp-csi / ESP32-CSI-Tool** | per-subcarrier I/Q, ~100 Hz class, cheap | 1 antenna, 20 MHz, unstable phase, LLTF/HT-LTF-only, driver-level constraints ([Espressif esp-csi](https://github.com/espressif/esp-csi)) |
| **ESPectre** (GPL-3.0, ESPHome) | motion detection done on-device; the credible baseline | motion only by design; accuracy is author-run |
| **BFI / beamforming feedback** | sensing *without* a CSI driver — works on commodity APs and phones | needs a NIC/firmware that exposes it (nexmon-class, PicoScenes); not the ESP32 |
| **CSIKit / PicoScenes** | parse/middleware; research standard | PicoScenes Pro is $1,500-class SDR; not a home product |
| **802.11bf devices (2027+)** | standardized reports from an AP | no consumer API known; you get what the vendor exposes |

Practical read for this repo: **the ESP32 path is the correct *cheap test* of
the sensing claim, and the wrong path to spatial mapping.** If G2 fails on
ESP32, the cheapest credible escalation is *not* more ESP32s — it is either
(a) BFI capture on a supported NIC (better SNR, real antenna diversity, no
custom firmware) or (b) the mmWave pivot already in the runbook.

---

## 6. Market reality, 2026-12

- **ISP-bundled WiFi motion is real and scaling**: Comcast Xfinity (Aug 2026,
  opt-in), Deutsche Telekom field tests. The value is sold as *security
  monitoring*, not mapping.
- **Silicon is shipping**: Synaptics markets Wi-Fi sensing in its WiFi
  chipsets, which is the quiet prerequisite for the above.
- **Retail standalone WiFi sensing remains a graveyard**: Linksys Aware dead
  (2024), Plume Sense winding down (2026). Consistent with the 2026-12-14
  landscape; nothing reverses it.
- **Positioning of the modalities is stable**: WiFi = lower spatial
  resolution, longer range, through-wall, privacy-preserving-by-absence-of-
  camera; mmWave = cm-level, needs a path, does not go through walls
  (Cognitive Systems' own comparison says exactly this — a competitor
  conceding the boundary). Cheap mmWave (LD2410/LD2450) stays the budget
  still-presence answer.

---

## 7. What to change in this repo

1. **Nothing in the gates.** G1 (yield), G2 (presence vs empty-room +
   walk-ins + perturb window), G3 (breathing MAE) all remain the right tests.
   The 2026 literature raises confidence that they are *the* tests.
2. **Add two citations, not prose.** In `docs/landscape.md` lesson 3 (privacy)
   add 802.11bf-2025 / 802.11bi-2026 status; in the README research callout
   add the two 2026 surveys as independent backing for "unsafe to rely on".
3. **Consider a BFI arm as a *third* pivot option** in
   `docs/alternatives-pivot-runbook.md`, ordered after "more nodes/fusion" and
   before/instead of mmWave when the failure mode is signal quality rather
   than geometry.
4. **Keep "mapping" explicitly out of scope**, and say why with the bandwidth
   table — a physics reason survives review; an effort reason doesn't.
5. **Do not adopt any accuracy number from §4 or §5** into gate thresholds.
   They are all author-run; `config/gates.json` stays as pre-registered.

---

## 8. Open questions worth one focused search each

- Does any 802.11bf-conformant consumer AP expose sensing reports to a third
  party (HA integration, local API)? None found in this sweep.
- ESPectre's dataset: does the repo publish raw CSI + labels, or only scores?
  (Determines whether it qualifies as an independent baseline or only as a
  comparator.)
- Is there any *independent* replication of a sub-1 m device-free 2D
  localization result in a normal furnished room? Not found; RTI papers are
  author-run.

## Sources

Standards: [ieee802.org/11 status](https://www.ieee802.org/11/) ·
[802.11bf-2025](https://doi.org/10.1109/IEEESTD.2025.11184214) ·
[802.11bi-2026](https://standards.ieee.org/ieee/802.11bi/12331/) ·
[sensing-group 2026-11-09 analysis](https://sensing-group.com/news/2026-11-09-wifi-standards-11bf-11bi)

Surveys: [generalizability, COMST 2026](https://arxiv.org/abs/2503.08008) ·
[reproducibility, Comput. Commun. 2026](https://www.sciencedirect.com/science/article/pii/S0140366426000216)

Spatial: [3D point clouds](https://arxiv.org/abs/2410.16303) ·
[BeamLens BFI](https://arxiv.org/abs/2611.16185) ·
[cross-room tracking](https://arxiv.org/abs/2609.34797) ·
[RTI+CNN](https://www.nature.com/articles/s41598-025-99694-2) ·
[RIS scan](https://dl.acm.org/doi/10.1145/3625687.3625806)

Tooling: [esp-csi](https://github.com/espressif/esp-csi) ·
[ESPectre performance](https://github.com/francescopace/espectre/blob/main/PERFORMANCE.md) ·
[ESP32-CSI-Tool](https://stevenmhernandez.github.io/ESP32-CSI-Tool/) ·
[BFMSense NSDI'24](https://www.usenix.org/conference/nsdi24/presentation/yi)

Market/modality: [mmWave vs Wi-Fi (Cognitive Systems)](https://www.cognitivesystems.com/mmwave-vs-wi-fi-sensing-whats-the-difference) ·
[Comcast WiFi Motion](https://www.xfinity.com/support/articles/wifi-motion-faqs) ·
[Register, 2026-08-19](https://www.theregister.com/security/2026/08/19/comcast-gives-its-wi-fi-motion-detector-a-security-makeover/5289572)
