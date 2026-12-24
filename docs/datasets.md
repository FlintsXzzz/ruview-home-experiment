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
| `jsonl` | one object per line | native; malformed lines are skipped (`--strict` fails) |
| `json` | list of objects, or `{"frames": [...]}` | wrapper keys `frames`/`rows`/`data` |
| `csv` | header row | Excel-style quoting; lists in a cell like `"1 2 3"` |
| `npy` | NumPy `.npy` v1/v2/v3 | pure-Python reader: C-order numeric 1-D/2-D arrays (float/int). Fortran order and object dtypes are rejected, not guessed. |
| `mat` | MATLAB v5 `.mat` | pure-Python reader for numeric matrices, including zlib-compressed elements. `--mat-key` picks a variable, `--mat-transpose` turns a column vector into one row, and `--mat-slice AXIS,INDEX` selects a plane from 3-D+ arrays. Structs/cells/char arrays are skipped. |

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

Dataset-native containers are converted **once with the dataset's own
tooling** where needed - this repo never guesses a private layout.

| Dataset | Verified format | Recipe |
|---|---|---|
| **MM-Fi** (NeurIPS 2023, [arXiv 2305.10345](https://arxiv.org/abs/2305.10345)) | `E{01-04}/S{01-40}/A{01-27}/wifi-csi/frame*.mat`, MATLAB v5, key `CSIamp` (3-D); labels come from the directory names, no timestamps | Export a 2-D slice of `CSIamp` to `.npy`/`.mat` with the MMFi toolbox, then `--format npy --fs <documented rate> --dataset mm-fi --label-col ...` (or import the `.mat` directly if it is 1-D/2-D) |
| **Exposing the CSI** (Cominelli et al., [arXiv 2302.00992](https://arxiv.org/abs/2302.00992)) | Zenodo records S1-S7, CC-BY-4.0; raw traces are Python pickle, processed output is HDF5 | Run their SHARP pipeline first, then export a table to CSV/JSONL and import |
| **Widar 3.0** | `.mat` CSI + BVP annotations (format unverified against a primary source) | Export the amplitude matrix to `.npy`, pass the documented rate |
| **UT-HAR** | `.zip` mirror only; format unverified | Verify the archive, export to CSV/NPY, then import |
| **SignFi** (IMWUT 2018, [DOI](https://doi.org/10.1145/3191755)) | `dataset_lab_276_dl.mat` etc., MATLAB v5, variable `csid_lab` of shape (200, 30, 3, 5520); `sign_labels.csv` has the 276 labels; restricted terms of use | Slice to a 2-D frame matrix, import with `--format mat --mat-key csid_lab`, join labels from the CSV |
| **Monostatic COTS-laptop CSI** (PerCom 2026 WiSense, [arXiv:2603.10845](https://arxiv.org/abs/2603.10845), [DOI](https://doi.org/10.1109/percomworkshops68308.2026.11585301)) | `JessicaSanson/Wi-Fi_Monostatic_Human_Sensing_CSI_Intel` on Hugging Face; 160 MHz / 512 subcarriers / ~100 Hz, `csi1-N-real`/`csi1-N-imag` pairs, `unix_timestamp`, video-aligned `labels.csv` | `--format csv --real-prefix csi1- --imag-prefix csi1- --ts-col unix_timestamp --dataset monostatic-laptop` |

`.mat` import reads MATLAB v5 numeric matrices, including zlib-compressed
elements. A 3-D+ variable (e.g. MM-Fi's `CSIamp`) needs an explicit
`--mat-slice AXIS,INDEX` - no axis is guessed for you - while structs, cells
and char arrays are skipped rather than reinterpreted.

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

## Real-data checks (not synthetic)

### Intel Wi-Fi CSI Respiratory Dataset (Zenodo 20122379, CC-BY-4.0)

20 MHz / 52-subcarrier Intel-CSI CSV with `timestamp` and `real-N`/`imag-N`
columns, empty / one-sitting / one-sitting-one-walking traces:

```bash
python3 scripts/datasets.py --input CSI_complex1_..._OneSittingOneWalking.csv \
    --format csv --dataset intel-csi-respiratory \
    --real-prefix real- --imag-prefix imag- --ts-col timestamp --out frames.jsonl
python3 scripts/csi_receiver.py --replay frames.jsonl
```

`[measured on this public dataset]`: `scripts/csi_receiver.py --replay` fired
on the walking trace and stayed quiet on the empty trace (receiver heuristic),
but Wraith's production `CsiAnalyzer.motion` did **not** separate empty from
any 20 MHz labeled condition on a full-file benchmark
(`scripts/benchmark_csi_presence.py`, 52 subcarriers, ~62 Hz, warmup 3 s):

| condition vs empty | n | median | p25 | p95 | median ratio | verdict |
|---|---:|---:|---:|---:|---:|---|
| empty (baseline) | 4477 | 0.0105 | 0.0098 | 0.0165 | - | - |
| sitting+walking | 2127 | 0.0107 | 0.0103 | 0.0145 | 1.019 | FAIL |
| sitting-only | 5185 | 0.0116 | 0.0111 | 0.0130 | 1.105 | FAIL |
| sitting+computer (IF) | 3768 | 0.0114 | 0.0105 | 0.0139 | 1.086 | FAIL |
| sitting+walking (WiSENSE26 paper) | 2514 | 0.0116 | 0.0109 | 0.0136 | 1.105 | FAIL |
| sitting+computer (WiSENSE26 paper, IF) | 3199 | 0.0121 | 0.0113 | 0.0145 | 1.152 | FAIL |

Criterion: `empty p95 < motion p25`. All FAIL (empty has a noisy high tail;
sitting conditions shift medians slightly but do not separate cleanly). This is
an honest negative benchmark for the current motion heuristic on this dataset,
not a live-room claim. Breathing confidence stayed around ~0.1 (not credible).
No paced-breathing ground truth is present, so this does not unlock G3.

`[measured, 2026-12-24]` The 160 MHz Zenodo 20122379 files
(`..._160MHz_Empty.csv`, 3960 rows; `..._160MHz_OneSittingOneWalking.csv`,
1566 rows; 416 real/imag subcarrier pairs) were also downloaded and inspected.
Both files contain **constant CSI values across all rows** (sampled subcarriers
show std 0.0, min==max over the full file), so they are degenerate for
motion/breathing benchmarking and were not used as evidence.

## Wallhack1.8k (ESP32-CSI-Tool, Zenodo 8188999)

`scripts/benchmark_esp32_csi_presence.py` streams ESP32-CSI-Tool CSV captures
(`csi_data` interleaved I/Q int8 pairs) through the production
`wraith.csi.CsiAnalyzer` and reports motion-score distributions (benchmark
tier, not live-room evidence).

`[measured on public data, 2026-12-24]` Wallhack1.8k (Zenodo 8188999,
CC-BY-4.0, LOS/BQ, ESP32 20 MHz, 100 Hz, first 8000 packets / ~80 s per file,
`window=512 top_k=12 compute_every=4 warmup_s=3`):

| case | n | mean | median | p25 | p95 | median ratio vs empty | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| empty / no presence (`b1.csv`) | 7997 | 0.2614 | 0.1955 | 0.0976 | 0.6546 | - | baseline |
| walking (`w1.csv`) | 7997 | 0.4898 | 0.6238 | 0.1798 | 0.8596 | 3.191 | FAIL gate |
| walking+arm-waving (`ww1.csv`) | 7997 | 0.4895 | 0.6523 | 0.1853 | 0.8516 | 3.337 | FAIL gate |

`[measured on public data, 2026-12-24]` Wallhack1.8k LOS/PIFA (same capture settings,
8000-packet slice):

| case | n | mean | median | p25 | p95 | median ratio vs empty | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| empty / no presence (`b1.csv`) | 7997 | 0.2061 | 0.2067 | 0.0422 | 0.5074 | - | baseline |
| walking (`w1.csv`) | 7997 | 0.2515 | 0.1315 | 0.0623 | 0.5784 | 0.252 | FAIL gate |
| walking+arm-waving (`ww1.csv`) | 7997 | 0.2627 | 0.1348 | 0.0996 | 0.6098 | 0.263 | FAIL gate |

`[measured on public data, 2026-12-24]` Wallhack1.8k NLOS/BQ (same capture
settings, 8000-packet slice):

| case | n | mean | median | p25 | p95 | median ratio vs empty | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| empty / no presence (`b1.csv`) | 7997 | 0.0728 | 0.0672 | 0.0285 | 0.1971 | - | baseline |
| walking (`w1.csv`) | 7700 | 0.3185 | 0.4000 | 0.0779 | 0.5674 | 5.952 | FAIL gate |
| walking+arm-waving (`ww1.csv`) | 7700 | 0.2823 | 0.3401 | 0.0813 | 0.4911 | 5.061 | FAIL gate |

Criterion: `empty p95 < motion p25`. **FAIL** for the conservative gate in all
slices (LOS/BQ, NLOS/BQ, LOS/PIFA, NLOS/PIFA). LOS/BQ empty baseline is
noisy/spiky (p95 0.6546); NLOS/BQ empty is cleaner (p95 0.1971) and motion
medians separate more strongly (5-6x); LOS/PIFA shows motion medians *below*
the empty median (ratio 0.25-0.26) - the current heuristic does not separate
these antenna/room pairs on this slice. Honest mixed
evidence (motion energy elevated where applicable), not a gate pass and not a
live-room claim.

`[measured on public data, 2026-12-24]` Wallhack1.8k NLOS/PIFA (same capture settings,
8000-packet slice):

| case | n | mean | median | p25 | p95 | median ratio vs empty | verdict |
|---|---:|---:|---:|---:|---:|---:|---|
| empty / no presence (`b1.csv`) | 7510 | 0.1116 | 0.094 | 0.0579 | 0.2329 | - | baseline |
| walking (`w1.csv`) | 7997 | 0.3574 | 0.3807 | 0.0819 | 0.663 | 4.05 | FAIL gate |
| walking+arm-waving (`ww1.csv`) | 7997 | 0.3702 | 0.3998 | 0.0825 | 0.7446 | 4.253 | FAIL gate |

### Monostatic COTS-laptop CSI (PerCom 2026 WiSense)

`JessicaSanson/Wi-Fi_Monostatic_Human_Sensing_CSI_Intel` on Hugging Face:
**no ESP32 and no modified hardware** - a single unmodified laptop transmits
and receives (monostatic full-duplex), 160 MHz / 512 subcarriers / ~100 Hz,
with video-aligned distance-zone labels (`labels.csv`, epoch-ms timings) for
approach/leave walks plus a static-breathing recording.

```bash
python3 scripts/datasets.py --input walking_HP/csi.csv --format csv \
    --dataset monostatic-laptop --real-prefix csi1- --imag-prefix csi1- \
    --ts-col unix_timestamp --out frames.jsonl
python3 scripts/range_doppler.py --input frames.jsonl --fs 100 \
    --bandwidth 160e6 --bg-from 5 --bg-to 25 \
    --labels walking_HP/labels.csv
```

`[measured on this public dataset]` (256 sliding 0.64 s windows, 64-frame
Doppler FFT, static background = median of 5-25 s):

- **Amplitude-only motion CV fails to separate presence**: seated `sit`
  windows scored 0.224-0.245 while walking zones 5-8 scored 0.055-0.061.
  Wraith's simple per-subcarrier amplitude variance is **not** transferable
  to monostatic laptop CSI; do not treat it as validated on this hardware.
- **Range-Doppler separates macro motion in median, with overlap**:
  `stand_up` 1.51, `stand_down` 1.44 vs far walking zones 4-8 / `out`
  0.537-0.540 (`motion_ratio`). Close approach (zone 1) reached 0.705, and
  quiet `sit` was 0.708 overall (0.750 inside the background reference,
  max 8.25). The distributions **overlap**, so this is a research cue, not a
  calibrated presence gate. The static self-interference term leaks strongly
  into the first delay bins (0-1.9 m), which is why range filtering matters.

### RF-DS replication (negative result)

`wraith/rfds.py` + `scripts/rfds.py` replicate the Range-Filtered Doppler
Spectrum method of [Sanson, Shah & Frascolla, PerCom 2026 WiSense
(arXiv:2603.10845)](https://arxiv.org/abs/2603.10845) (Best Paper):
per-gate high-pass MTI FIR, matched filtering at 9 range gates, clipped
adaptive noise floor, 3-frame detection-window averaging and majority vote.

On the public `walking_HP` dataset (8,133 decisions, 12 dB threshold, 100 Hz,
160 MHz), this replication does **not** reproduce the paper's reported
94-96.5% cross-platform accuracy:

| Label | n | present % | median SNR (dB) |
|---|---:|---:|---:|
| zone 1 (1 m) | 334 | 30.2% | 7.10 |
| zone 2 (2 m) | 327 | 36.7% | 9.76 |
| zone 3 (3 m) | 430 | 14.9% | 7.14 |
| zone 4-8 / out | 2,672 | 0.3% | 0.11-2.80 |
| sit | 3,270 | 4.0% | -0.21 |
| stand_up / stand_down | 1,081 | 39-79% | 10.55-15.99 |

Near-vs-far (zones <= 2 m = present) accuracy is only **0.459**. Far zones
cleanly read absent (a useful negative control), but close approach is missed
because the strong static/self-interference term still leaks into the near
gates and the adaptive noise floor is raised by the walk itself. This is
recorded as an honest negative result; RF-DS is **not** wired into Wraith's
live presence decision. Differences from the paper include a single
general-purpose MTI FIR vs. their tuned 64-step design, and no access to the
raw driver's pre-calibrated phase alignment.

### Paced-breathing G3 benchmark (17 subjects, 85 recordings)

`AlbanyArmenta0711/WiFi-CSI-MiningTool` ([paper DOI](https://doi.org/10.1016/j.pmcj.2023.101768),
GPLv3 data - **not vendored here**) contains 17 subjects paced at
9/12/15/18/21 BPM, recorded with the Linux 802.11n CSI Tool: headerless
`S#_AMP_PHASE/s#_<BPM>BPM.csv` with `timestamp, 90 amplitudes, 90 phases`
(~25 Hz), plus accelerometer ground truth in `S#_GT`.

```bash
# download the CSVs yourself from the repository above, then:
python3 scripts/g3_breathing.py --data /path/to/Datasets/Subjects/Breathing \\
    --pattern 'S*_AMP_PHASE/*.csv' --out g3.json
```

`scripts/g3_breathing.py` runs **Wraith's production functions**
(`variance_ratio_select`, `hampel_series`, `detrend_linear`,
`breathing_estimate`) over non-overlapping 20 s windows, compares each estimate
to the metronome rate in the filename, and scores against `config/gates.json`
(`g3_max_mae_bpm = 2.0`, `g3_min_samples = 60`).

`[benchmark on public data]` - **85 files, 1,183 locked / 1,190 total windows,
MAE 2.341 BPM, coverage 99.4% -> FAIL (criterion <= 2.0 BPM):**

| Paced BPM | Windows | Median estimate | MAE (BPM) |
|---:|---:|---:|---:|
| 9 | 236 | 9.0 | 1.42 |
| 12 | 237 | 12.0 | 1.70 |
| 15 | 238 | 15.0 | 2.46 |
| 18 | 234 | 18.0 | 2.93 |
| 21 | 238 | 21.0 | 3.19 |

The **median is exact at every paced rate**, so the estimator's
frequency-tracking is real, but per-window variance is too high for G3,
especially at faster rates. A subset of one subject (S10) happened to pass
(MAE 0.90 over 69 windows) - that is exactly why the full 17-subject run
matters. Sanity check (accelerometer z-axis, same band estimator, ~25 Hz, 20 s windows):
S10/15BPM → whole 15.0 (conf 0.521), window median 15.0; S1/9BPM → 9.0/9.0;
S10/18BPM → 18.0/18.0; S17/12BPM → 12.0/13.2; S1/15BPM → whole 30.0 (harmonic,
conf 0.412) but window median 15.0; S5/21BPM → whole 30.0, window median 22.2.
The paced filename is the protocol target; the accelerometer is an independent
sensor reference (it can also show harmonics in whole-file scoring), so the
benchmark compares estimator output to the paced target, not to a medical
ground truth.

**Confidence-coverage tradeoff (subject-held-out).** Selecting a confidence
threshold on subjects S1-S8 and evaluating on held-out S9-S17:

| Split | `conf>=0.05` | | `conf>=0.15` (picked on S1-S8) | |
|---|---:|---:|---:|---:|
| | MAE (BPM) | coverage | MAE (BPM) | coverage |
| train S1-S8 | 2.221 | 99.3% | 0.398 | 40.4% |
| held-out S9-S17 | 2.447 | 99.5% | 0.502 | 33.0% |
| all 17 | 2.341 | 99.4% | 0.448 | 36.5% |

This means the estimator is accurate **when it locks with confidence**, but
it locks on only ~1/3 of windows on this dataset at that threshold. Raising
`--conf-min` is therefore an honest "report no-lock when uncertain" mode, not
a free G3 pass - the G3 gate as written applies to the windows scored, and
low coverage is its own limitation. G3 remains **unlocked / FAIL**.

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
