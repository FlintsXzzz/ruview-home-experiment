# Datasets: reusing real CSI without any hardware

The repo's replay tools consume one canonical row:

```json
{"ts": 0.0, "node_id": 1, "amplitudes": [12.0, 13.5], "phases": [0.1, -0.2],
 "rssi": -57, "label": "walk", "dataset": "mm-fi"}
```

`scripts/datasets.py` converts portable formats into that shape so public CSI
datasets can drive `csi_receiver.py --replay`, `scripts/scope.py` and Wraith's
CSI analytics with no ESP32 and no radio.

## Supported input formats

| Format | How | Notes |
|---|---|---|
| `jsonl` | one object per line | native; malformed lines are skipped |
| `json` | list of objects, or `{"frames": [...]}` | wrapper keys `frames`/`rows`/`data` |
| `csv` | header row | Excel-style quoting; lists in a cell like `"1 2 3"` |
| `npy` | NumPy `.npy` v1/v2/v3 | pure-Python reader: C-order numeric 1-D/2-D arrays (float/int). Fortran order and object dtypes are rejected, not guessed. |

## Column mapping

```
--amp-col amplitudes     --amp-prefix amp_   (fallback: amp_0, amp_1, ...)
--phase-col phases       --ts-col ts         --rssi-col rssi
--label-col activity     --node-col node_id  --label fixed-label
--fs 100                 (synthesize ts when rows have none)
```

Rows without at least two amplitudes are dropped. Missing phases/RSSI are
omitted, never invented. `--dataset NAME` only tags provenance and prints the
recipe below; it never pretends to parse a native container.

## Per-dataset recipes

Dataset-native containers (`.mat`, `.pcap`, proprietary binaries) are
converted **once with the dataset's own tooling** - this repo does not guess
private layouts.

| Dataset | Recipe |
|---|---|
| **MM-Fi** (NeurIPS 2023) | WiFi CSI ships as MATLAB arrays from the Atheros tool. Export amplitude/phase to `.npy` with the dataset's scripts, then `--format npy --fs <documented rate> --dataset mm-fi`. |
| **Exposing the CSI** (Cominelli et al.) | Wi-Fi 6 CSI release; export frames to JSONL/CSV using their tooling, then import. |
| **Widar 3.0** | CSI/BVP in `.mat`; export the amplitude matrix to `.npy`, pass the documented rate. |
| **UT-HAR** | CSI `.mat` + activity labels; export to `.npy` and join the labels through a CSV (`--label-col`). |
| **SignFi** | One `.mat` per gesture; export each and import with `--label <gesture>`. |

Always pass the rate the dataset documents (`--fs`); the Nyquist guard
(`scripts/nyquist.py`) tells you whether that rate can support the claim you
want to test.

## Worked example

```bash
# 1) convert a dataset export to canonical rows
python3 scripts/datasets.py --input wifi_csi.npy --format npy \
    --fs 100 --dataset mm-fi --out frames.jsonl

# 2) sanity-check the sample rate before any spectral claim
python3 scripts/nyquist.py --check frames.jsonl

# 3) replay through the existing receiver / scope / Wraith
python3 scripts/csi_receiver.py --replay frames.jsonl
python3 scripts/scope.py --replay frames.jsonl
python3 -m wraith --simulate --csi-file frames.jsonl
```

Anything produced this way is `[benchmark]`-tier at best (a public dataset run
by you), never `[measured]` evidence about your room.

## Pose scoring

`scripts/evaluate_pose.py` scores replayed keypoint predictions:

```json
{"frame": 0, "keypoints": [[x, y, z], ...]}
```

It reports `mpjpe_raw`, root-aligned `mpjpe`, and `pa_mpjpe` (optimal
scale/rotation/translation via Horn's quaternion method) plus per-joint
errors. Report all three: PA alone hides scale and translation errors. A good
number is a property of a model **and** a dataset **and** a split - never
evidence of live sensing.

## Licenses

Each dataset carries its own license. Check it before redistributing rows or
derived artifacts; this repo only ships synthetic fixtures.
