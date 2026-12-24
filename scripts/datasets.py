#!/usr/bin/env python3
"""Import public WiFi CSI datasets into the canonical replay rows.

The repo's tools speak one row shape:

    {"ts": ..., "node_id": ..., "amplitudes": [...], "phases": [...],
     "rssi": ..., "label": ..., "dataset": ...}

This importer reads the *portable* formats (JSONL, JSON, CSV, NPY) so CSI from
MM-Fi, Widar, UT-HAR, SignFi, "Exposing the CSI" or your own capture can be
replayed through csi_receiver.py, scope.py and Wraith without extra hardware.
Dataset-native containers (.mat/.pcap) are converted once with the dataset's
own tooling first - see docs/datasets.md; this script never guesses a private
layout.

`--dataset NAME` only tags provenance (and prints the documented recipe); it
does not silently pretend to parse that dataset's native format.

Usage:
  python3 scripts/datasets.py --input frames.npy --format npy --fs 100 \
      --dataset mm-fi --out frames.jsonl
  python3 scripts/datasets.py --input dump.csv --format csv \
      --amp-col amplitudes --ts-col ts --label-col activity --out frames.jsonl
  python3 scripts/datasets.py --input rows.json --format json --out frames.jsonl
"""

import argparse
import csv
import json
import math
import re
import struct
import sys
import zlib
from pathlib import Path

#: Provenance labels only: each is a documented conversion recipe, never a
#: native parser. Rates must come from the dataset's own documentation.
DATASETS = {
    "mm-fi": "WiFi CSI via Atheros tool; convert .mat to .npy with the dataset's "
             "tooling, keep amplitude+phase, pass the documented rate with --fs.",
    "widar": "CSI/BVP in .mat; export amplitude arrays to .npy, pass the rate "
             "from the dataset docs with --fs.",
    "ut-har": "CSI in .mat with activity labels; export to .npy + a labels CSV, "
              "join with --label-col.",
    "signfi": "Per-gesture .mat files; export each to .npy and import them one "
              "by one with --label set on the command line.",
    "exposing-csi": "Wi-Fi 6 CSI from the Exposing-the-CSI release; export their "
                    "frames to JSONL/CSV first, then import.",
    "intel-csi-respiratory": "Intel Wi-Fi CSI respiratory dataset (Zenodo "
                             "20122379, CC-BY-4.0): CSV with timestamp and "
                             "real-N/imag-N columns; use --real-prefix real- "
                             "--imag-prefix imag- --ts-col timestamp.",
    "monostatic-laptop": "Monostatic COTS-laptop CSI (Hugging Face "
                         "JessicaSanson/Wi-Fi_Monostatic_Human_Sensing_CSI_Intel, "
                         "PerCom 2026 WiSense): 512-subcarrier CSV with "
                         "csi1-N-real/csi1-N-imag and csi2-... pairs; use "
                         "--real-prefix csi1- --imag-prefix csi1- "
                         "--ts-col unix_timestamp (csi2 is the second LTF).",
}

_IQ_SUFFIXES = (("-real", "-imag"), ("_real", "_imag"), (".real", ".imag"))


def _iq_pairs(obj, real_prefix, imag_prefix):
    """I/Q columns -> (amplitudes, phases), or ([], []) when absent.

    Supports ``real-0`` / ``imag-0`` (prefix + index) and ``csi1-0-real`` /
    ``csi1-0-imag`` (prefix + index + suffix, when both prefixes match).
    The suffix layout is common in Nexmon / csiread CSV exports.
    """
    amps, phases = [], []
    idx = 0
    while f"{real_prefix}{idx}" in obj and f"{imag_prefix}{idx}" in obj:
        re_v = _num(obj[f"{real_prefix}{idx}"])
        im_v = _num(obj[f"{imag_prefix}{idx}"])
        if re_v is None or im_v is None:
            break
        amps.append(math.hypot(re_v, im_v))
        phases.append(math.atan2(im_v, re_v))
        idx += 1
    if amps or real_prefix != imag_prefix:
        return amps, phases
    for r_suf, i_suf in _IQ_SUFFIXES:
        re_by_idx, im_by_idx = {}, {}
        for key, value in obj.items():
            if not key.startswith(real_prefix):
                continue
            body = key[len(real_prefix):]
            for suf, bucket in ((r_suf, re_by_idx), (i_suf, im_by_idx)):
                if body.endswith(suf) and body[:-len(suf)].isdigit():
                    bucket[int(body[:-len(suf)])] = value
        common = sorted(set(re_by_idx) & set(im_by_idx))
        if len(common) >= 2:
            amps, phases = [], []
            for i in common:
                re_v, im_v = _num(re_by_idx[i]), _num(im_by_idx[i])
                if re_v is None or im_v is None:
                    break
                amps.append(math.hypot(re_v, im_v))
                phases.append(math.atan2(im_v, re_v))
            if len(amps) >= 2:
                return amps, phases
    return [], []


_NPY_DTYPES = {
    "<f4": "f", "<f8": "d", "<i2": "h", "<i4": "i", "<i8": "q",
    "<u1": "B", "<u2": "H", "<u4": "I", "<u8": "Q",
    ">f4": "f", ">f8": "d", ">i2": "h", ">i4": "i", ">i8": "q",
    ">u1": "B", ">u2": "H", ">u4": "I", ">u8": "Q",
    "|u1": "B", "|i1": "b",
}


def read_npy(path):
    """Minimal pure-Python .npy reader -> list of rows (lists of numbers).

    Supports v1/v2/v3 headers, C-ordered numeric arrays of 1 or 2 dimensions.
    Rejects object/structured dtypes and Fortran order instead of guessing.
    Any malformed input raises ValueError (never a struct/Unicode error).
    """
    try:
        return _read_npy(path)
    except ValueError:
        raise
    except (struct.error, UnicodeDecodeError, IndexError, OverflowError) as exc:
        raise ValueError(f"malformed .npy file: {exc}") from exc


def _read_npy(path):
    raw = Path(path).read_bytes()
    if raw[:6] != b"\x93NUMPY":
        raise ValueError("not a .npy file")
    major = raw[6]
    if major == 1:
        hlen = struct.unpack("<H", raw[8:10])[0]
        start = 10
    elif major in (2, 3):
        hlen = struct.unpack("<I", raw[8:12])[0]
        start = 12
    else:
        raise ValueError(f"unsupported .npy version {major}")
    header = raw[start:start + hlen].decode("latin1")
    data = raw[start + hlen:]
    descr_m = re.search(r"['\"]descr['\"]\s*:\s*['\"]([^'\"]+)['\"]", header)
    descr = descr_m.group(1) if descr_m else ""
    fortran = bool(re.search(r"['\"]fortran_order['\"]\s*:\s*True", header))
    shape_m = re.search(r"['\"]shape['\"]\s*:\s*\(([^)]*)\)", header)
    shape = tuple(int(x) for x in shape_m.group(1).split(",") if x.strip()) \
        if shape_m else ()
    if descr not in _NPY_DTYPES:
        raise ValueError(f"unsupported dtype {descr!r}")
    if fortran:
        raise ValueError("Fortran-ordered arrays are not supported")
    if len(shape) not in (1, 2):
        raise ValueError(f"expected a 1-D or 2-D array, got shape {shape}")
    code = _NPY_DTYPES[descr]
    endian = ">" if descr.startswith(">") else "<"
    size = struct.calcsize(endian + code)
    count = math.prod(shape) if shape else 0
    if len(data) < count * size:
        raise ValueError("truncated .npy payload")
    flat = struct.unpack(endian + code * count, data[:count * size])
    if len(shape) == 1:
        return [list(flat)]
    cols = shape[1]
    return [list(flat[i * cols:(i + 1) * cols]) for i in range(shape[0])]


# --------------------------------------------------------------------------
# MATLAB v5 .mat reader (numeric matrices only)
# --------------------------------------------------------------------------
_MAT_CLASS = {6: "double", 7: "single", 8: "int8", 9: "uint8", 10: "int16",
              11: "uint16", 12: "int32", 13: "uint32", 14: "int64", 15: "uint64"}
_MAT_STRUCT = {"double": "d", "single": "f", "int8": "b", "uint8": "B",
               "int16": "h", "uint16": "H", "int32": "i", "uint32": "I",
               "int64": "q", "uint64": "Q"}


def _mat_elements(raw, endian):
    """Yield (type, payload) data elements from a MAT v5 stream."""
    pos, n = 0, len(raw)
    while pos + 8 <= n:
        word = struct.unpack(endian + "I", raw[pos:pos + 4])[0]
        if word >> 16:  # small data element: size packed in the high half
            mtype, msize = word & 0xFFFF, word >> 16
            payload = raw[pos + 4:pos + 4 + msize]
            pos += 8
        else:
            mtype = word
            msize = struct.unpack(endian + "I", raw[pos + 4:pos + 8])[0]
            pos += 8
            payload = raw[pos:pos + msize]
            pos = (pos + msize + 7) & ~7  # elements are 8-byte aligned
        if mtype == 15:  # miCOMPRESSED
            try:
                yield from _mat_elements(zlib.decompress(payload), endian)
            except zlib.error:
                continue
        else:
            yield mtype, payload


def _mat_matrix(payload, endian):
    """Parse one miMATRIX payload -> (name, dims, flat values, column-major)."""
    els = list(_mat_elements(payload, endian))
    if len(els) < 4:
        raise ValueError("truncated MAT matrix")
    _flags_t, flags = els[0]
    klass = struct.unpack(endian + "I", flags[4:8])[0] if len(flags) >= 8 else 6
    _dims_t, dims_raw = els[1]
    dims = struct.unpack(endian + "i" * (len(dims_raw) // 4), dims_raw)
    _name_t, name_raw = els[2]
    name = name_raw.decode("latin1").strip("\x00")
    _data_t, data = els[3]
    label = _MAT_CLASS.get(klass)
    if label is None:
        raise ValueError(f"unsupported MAT class {klass} for variable {name!r}")
    code = _MAT_STRUCT[label]
    step = struct.calcsize(endian + code)
    count = math.prod(dims) if dims else 0
    if len(data) < count * step:
        raise ValueError(f"truncated data for MAT variable {name!r}")
    values = struct.unpack(endian + code * count, data[:count * step])
    return name, tuple(dims), list(values)


def read_mat(path):
    """Read a MATLAB v5 file -> {variable: (dims, flat values)}.

    Values are in MATLAB's native column-major order; use :func:`mat_2d` to get
    rows. Supports numeric real matrices and zlib-compressed elements; structs,
    cells and character arrays are skipped (they are not CSI).
    """
    try:
        return _read_mat(path)
    except ValueError:
        raise
    except (struct.error, UnicodeDecodeError, IndexError, zlib.error,
            OverflowError) as exc:
        raise ValueError(f"malformed .mat file: {exc}") from exc


def _read_mat(path):
    raw = Path(path).read_bytes()
    if len(raw) < 128 or raw[:6] != b"MATLAB":
        raise ValueError("not a MATLAB v5 .mat file")
    endian = ">" if raw[126:128] == b"MI" else "<"
    version = struct.unpack(endian + "H", raw[124:126])[0]
    if version != 0x0100:
        raise ValueError("only MAT v5 files are supported")
    out = {}
    for mtype, payload in _mat_elements(raw[128:], endian):
        if mtype != 14:  # miMATRIX
            continue
        try:
            name, dims, values = _mat_matrix(payload, endian)
        except ValueError:
            continue  # struct/cell/char variable: not CSI
        out[name] = (dims, values)
    return out


def mat_2d(entry):
    """(dims, flat) -> rows. Raises for arrays with more than two dimensions."""
    dims, values = entry
    if len(dims) <= 1:
        return [list(values)]
    if len(dims) == 2:
        r, c = dims
        return [[values[r * j + i] for j in range(c)] for i in range(r)]
    raise ValueError(
        f"MAT variable is {len(dims)}-D; pass --mat-slice AXIS,INDEX (or export "
        f"a 2-D slice with the dataset's own tooling)")


def mat_slice(dims, values, axis: int, index: int):
    """Select one index along an axis of a column-major N-D array -> (dims, flat)."""
    if not (0 <= axis < len(dims)):
        raise ValueError(f"axis {axis} out of range for {len(dims)} dims")
    if not (0 <= index < dims[axis]):
        raise ValueError(f"index {index} out of range for axis {axis} "
                         f"(size {dims[axis]})")
    strides = [1]
    for d in dims[:-1]:
        strides.append(strides[-1] * d)
    base = strides[axis] * index
    new_dims = tuple(d for k, d in enumerate(dims) if k != axis)
    count = math.prod(new_dims) if new_dims else 1
    out = []
    for lin in range(count):
        rem, offset = lin, base
        for k, d in enumerate(new_dims):
            idx = rem % d
            rem //= d
            offset += idx * strides[k if k < axis else k + 1]
        out.append(values[offset])
    return new_dims, out


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_list(value):
    """'1.0 2.0 3.0' / '1,2,3' / '[1,2,3]' -> [1.0,2.0,3.0]."""
    if isinstance(value, (list, tuple)):
        return [float(v) for v in value if _num(v) is not None]
    text = str(value or "").strip().strip("[]")
    if not text:
        return []
    for sep in (";", "|", ","):
        if sep in text:
            parts = text.split(sep)
            break
    else:
        parts = text.split()
    out = []
    for part in parts:
        num = _num(part.strip())
        if num is not None:
            out.append(num)
    return out


def _row_from_mapping(obj, amp_col, phase_col, ts_col, rssi_col, label_col,
                      node_col, amp_prefix, fs, default_label, dataset,
                      real_prefix=None, imag_prefix=None):
    amps = _parse_list(obj.get(amp_col)) if amp_col in obj else []
    if not amps and amp_prefix:
        keys = sorted((k for k in obj if str(k).startswith(amp_prefix)),
                      key=lambda k: int(str(k)[len(amp_prefix):] or 0))
        amps = [v for v in (_num(obj.get(k)) for k in keys) if v is not None]
    phases = _parse_list(obj.get(phase_col)) if phase_col and phase_col in obj else []
    if not amps and real_prefix and imag_prefix:
        # I/Q column pairs (Intel / Nexmon-style CSI): |H| and arg(H).
        amps, phases = _iq_pairs(obj, real_prefix, imag_prefix)
    if len(amps) < 2:
        return None
    ts = _num(obj.get(ts_col)) if ts_col and ts_col in obj else None
    rssi = _num(obj.get(rssi_col)) if rssi_col and rssi_col in obj else None
    label = obj.get(label_col) if label_col and label_col in obj else default_label
    node = _num(obj.get(node_col)) if node_col and node_col in obj else 0
    out = {
        "ts": ts,
        "node_id": int(node or 0),
        "amplitudes": amps,
        "_fs": fs,  # consumed by main(), stripped from the output
    }
    if phases and len(phases) == len(amps):
        out["phases"] = phases
    if rssi is not None:
        out["rssi"] = rssi
    if label is not None:
        out["label"] = label
    if dataset is not None:
        out["dataset"] = dataset
    return out


def _iter_jsonl(path, strict=False):
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            if strict:
                raise ValueError(f"line {i}: malformed JSON")
            continue
        if isinstance(obj, dict):
            yield obj


def _iter_json(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(obj, dict):
        for key in ("frames", "rows", "data"):
            if isinstance(obj.get(key), list):
                obj = obj[key]
                break
        else:
            obj = [obj]
    if not isinstance(obj, list):
        raise ValueError("JSON must be a list of objects or {'frames': [...]}")
    for item in obj:
        if isinstance(item, dict):
            yield item


def _iter_csv(path):
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as f:
        for row in csv.DictReader(f):
            yield row


def _iter_npy(path):
    for amps in read_npy(path):
        yield {"amplitudes": amps}


def _iter_mat(path, key=None, transpose=False, slice_spec=None):
    data = read_mat(path)
    if key is not None:
        if key not in data:
            raise ValueError(
                f"MAT variable {key!r} not found; available: {sorted(data)}")
        entry = data[key]
    else:
        entry = next((e for e in data.values() if _is_2d(e)), None)
        if entry is None:
            raise ValueError(
                "no numeric 2-D MAT variable; pass --mat-key (and --mat-slice)")
    dims, values = entry
    if len(dims) > 2:
        if not slice_spec:
            raise ValueError(
                f"MAT variable is {len(dims)}-D {tuple(dims)}; pass "
                f"--mat-slice AXIS,INDEX to select a plane")
        dims, values = mat_slice(dims, values, slice_spec[0], slice_spec[1])
    matrix = mat_2d((dims, values))
    if transpose:
        matrix = [list(col) for col in zip(*matrix)]
    for row in matrix:
        yield {"amplitudes": [float(v) for v in row]}


def _is_2d(entry) -> bool:
    dims = entry[0]
    return len(dims) <= 2 and (not dims or dims[-1] >= 2)


def load_rows(path, fmt, strict=False, mat_key=None, mat_transpose=False,
              mat_slice=None):
    """Yield raw mappings from one file, whatever its format."""
    if fmt == "jsonl":
        return _iter_jsonl(path, strict=strict)
    if fmt == "json":
        return _iter_json(path)
    if fmt == "csv":
        return _iter_csv(path)
    if fmt == "npy":
        return _iter_npy(path)
    if fmt == "mat":
        return _iter_mat(path, key=mat_key, transpose=mat_transpose,
                         slice_spec=mat_slice)
    raise ValueError(f"unknown format {fmt!r}")


def convert(path, fmt, amp_col="amplitudes", phase_col="phases", ts_col="ts",
            rssi_col="rssi", label_col=None, node_col="node_id",
            amp_prefix="amp_", fs=None, default_label=None, dataset=None,
            limit=None, strict=False, stats=None, mat_key=None,
            mat_transpose=False, real_prefix=None, imag_prefix=None,
            mat_slice=None):
    """Convert one file into canonical rows.

    ``ts`` is taken from the row when present; otherwise a timeline is
    synthesized **only** when ``fs`` is given (never silently from a row
    index). ``stats`` (a dict, optional) collects read/kept/skipped counts.
    """
    stats = stats if stats is not None else {}
    stats.update({"read": 0, "kept": 0, "skipped": 0})
    rows = []
    t0 = None
    for obj in load_rows(path, fmt, strict=strict, mat_key=mat_key,
                         mat_transpose=mat_transpose, mat_slice=mat_slice):
        stats["read"] += 1
        row = _row_from_mapping(obj, amp_col, phase_col, ts_col, rssi_col,
                                label_col, node_col, amp_prefix, fs,
                                default_label, dataset, real_prefix,
                                imag_prefix)
        if row is None:
            stats["skipped"] += 1
            continue
        rate = row.pop("_fs")
        if row["ts"] is None and rate:
            if t0 is None:
                t0 = 0.0
            row["ts"] = t0
            t0 += 1.0 / rate
        if row["ts"] is None:
            raise ValueError(
                "rows have no timestamp; pass --fs to synthesize a timeline")
        rows.append(row)
        stats["kept"] += 1
        if limit and len(rows) >= limit:
            break
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", required=True, help="file to read")
    ap.add_argument("--format", required=True,
                    choices=["jsonl", "json", "csv", "npy", "mat"])
    ap.add_argument("--dataset", default=None, help="provenance label (see DATASETS)")
    ap.add_argument("--out", default=None, help="output JSONL (default: stdout)")
    ap.add_argument("--fs", type=float, default=None,
                    help="sample rate to synthesize ts when rows have none")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--amp-col", default="amplitudes")
    ap.add_argument("--amp-prefix", default="amp_",
                    help="fallback: columns named amp_0, amp_1, ...")
    ap.add_argument("--real-prefix", default=None,
                    help="fallback: I/Q pairs real-0/imag-0 (amplitude=|H|)")
    ap.add_argument("--imag-prefix", default=None,
                    help="imaginary part prefix matching --real-prefix")
    ap.add_argument("--phase-col", default="phases")
    ap.add_argument("--ts-col", default="ts")
    ap.add_argument("--rssi-col", default="rssi")
    ap.add_argument("--label-col", default=None)
    ap.add_argument("--node-col", default="node_id")
    ap.add_argument("--label", default=None, help="label for every row")
    ap.add_argument("--strict", action="store_true",
                    help="fail on malformed input instead of skipping it")
    ap.add_argument("--mat-key", default=None,
                    help="MAT variable to read (default: first 2-D numeric one)")
    ap.add_argument("--mat-transpose", action="store_true",
                    help="transpose the MAT matrix (column vector -> one row)")
    ap.add_argument("--mat-slice", default=None, metavar="AXIS,INDEX",
                    help="select one plane of a 3-D+ MAT variable")
    args = ap.parse_args(argv)

    if args.dataset and args.dataset not in DATASETS:
        print(f"error: unknown dataset {args.dataset!r}; known: "
              + ", ".join(sorted(DATASETS)), file=sys.stderr)
        return 2
    if args.dataset:
        print(f"note: {args.dataset}: {DATASETS[args.dataset]}", file=sys.stderr)
    if args.fs is not None and args.fs <= 0:
        print("error: --fs must be positive", file=sys.stderr)
        return 2

    slice_spec = None
    if args.mat_slice:
        try:
            axis_s, index_s = args.mat_slice.split(",", 1)
            slice_spec = (int(axis_s), int(index_s))
        except ValueError:
            print("error: --mat-slice must be AXIS,INDEX (e.g. 2,0)",
                  file=sys.stderr)
            return 2

    try:
        stats = {}
        rows = convert(
            args.input, args.format, amp_col=args.amp_col,
            phase_col=args.phase_col, ts_col=args.ts_col,
            rssi_col=args.rssi_col, label_col=args.label_col,
            node_col=args.node_col, amp_prefix=args.amp_prefix,
            fs=args.fs, default_label=args.label, dataset=args.dataset,
            limit=args.limit, strict=args.strict, stats=stats,
            mat_key=args.mat_key, mat_transpose=args.mat_transpose,
            mat_slice=slice_spec,
            real_prefix=args.real_prefix, imag_prefix=args.imag_prefix)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if stats.get("skipped"):
        print(f"note: skipped {stats['skipped']} unusable rows "
              f"of {stats['read']} (use --strict to fail instead)",
              file=sys.stderr)

    text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"wrote {len(rows)} rows to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
