# Learning path: the boring, proven route to WiFi CSI competence

Adopted from the FOSS research: the ESP32-CSI ecosystem has a stable
ladder underneath RuView's claims. Climb it in order; each stage ends
with an artifact you can inspect. Stages 0/2/3 are host-only (proof
stage: host); stages 1/4 need the node from docs/diy-build.md (target).

## Stage 0 — Vendor capture examples (host read + build)

- Repo: https://github.com/espressif/esp-csi (Apache-2.0)
- Read `get-started` (csi_recv / recv_router) and
  `esp-radar/wifi_sensing_demo` (built on `esp_wifi_sensing`).
- Artifact: notes on which boards the vendor ranks for CSI
  (C5 > C6 > C3 ≈ S3 > ESP32) and how a frame reaches your code.
- Why first: this is the CSI source every project above consumes.

## Stage 1 — Raw capture yourself (target)

- Repo: https://github.com/StevenMHernandez/ESP32-CSI-Tool (MIT)
  — or simply reuse the diy-build node capture before any algorithm.
- Capture 5 min of CSI to CSV in an empty room, then with a person
  walking. Artifact: two CSVs + `wc`/plot of amplitude variance.
  (If the two look identical, stop — no algorithm fixes dead data;
  revisit router prep in docs/diy-build.md.)

## Stage 2 — Parse with CSIKit (host)

- Repo: https://github.com/Gi-z/CSIKit (MIT, maintained, has tests)
- Load your Stage-1 capture, plot per-subcarrier amplitude/phase.
- Artifact: one plot + a paragraph: what changes when a person moves?
  This is the honest origin of every presence heuristic in this repo.

## Stage 3 — Benchmarks before beliefs (host)

- SenseFi (MIT): https://github.com/xyanchen/WiFi-CSI-Sensing-Benchmark
- CSI-Bench (MIT, NeurIPS 2025): real-world CSI dataset + train/eval.
- Run one activity-recognition baseline end-to-end on public data.
- Artifact: a results table with the dataset's own splits — and the
  cross-subject/cross-environment numbers, which are always worse.
  (RuView's MM-Fi headline is a random-split number; now you'll see
  why this repo insists on in-room measurement instead.)

## Stage 4 — This repo's tie-in (target → system)

- Feed your node through `scripts/csi_receiver.py`
  (docs/diy-build.md), score with `scripts/evaluate_g2.py`
  (config/gates.json), compare against ESPectre (Step 4b).
- Artifact: gate result JSON in `.arduino/evidence/system/` —
  the first number in this repo measured in *your* room.

## Pose/vitals research branch (optional, honestly labeled)

- Person-in-WiFi 3D (Apache-2.0): the strongest open WiFi-pose artifact
  (Intel 5300 rig, 91–125 mm joint error) — reading its paper/dataset
  card teaches more than any ESP32 pose demo currently published.
- VS_DATASET (MIT): mmWave vitals with clinical reference recordings —
  the evidence bar for breathing/HR claims.

## No-hardware branch (host only, nothing to buy)

CSI is unavailable from most laptop WiFi cards, but you can still work with
real CSI without buying anything:

- **If your NIC exposes CSI:** Nexmon CSI
  (https://github.com/seemoo-lab/nexmon_csi, Broadcom chips), Intel 5300
  (https://github.com/dhalperi/linux-80211n-csitool-supplementary) or Atheros
  (https://github.com/xieyaxiongfly/Atheros-CSI-Tool). Capture once, then
  replay offline forever. Wraith reads Nexmon pcap: `--csi-nexmon file.pcap`.
- **If it does not:** replay a public dataset through
  `scripts/csi_receiver.py --replay` and `scripts/scope.py --replay`
  (docs/datasets.md), and run `python3 -m wraith` for live RSSI sensing.
- **Artifact:** one imported dataset run plus a `scripts/nyquist.py` check,
  logged as `[benchmark]` - never `[measured]`.
- Ecosystem survey for choosing tools:
  [GitHub WiFi-sensing landscape](research/github-wifi-sensing-landscape-2026-12-23.md).
