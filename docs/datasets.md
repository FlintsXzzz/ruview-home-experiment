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
