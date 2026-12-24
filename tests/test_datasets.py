"""Tests for scripts/datasets.py (synthetic fixtures only)."""

import json
import math
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import datasets


def write_npy(path, values, shape, descr="<f4", fortran=False):
    """Write a minimal, spec-shaped .npy file independently of the reader."""
    header = (f"{{'descr': '{descr}', 'fortran_order': {fortran}, "
              f"'shape': {shape}, }}")
    pad = (-(10 + len(header) + 1)) % 64
    header += " " * pad + "\n"
    code = {"<f4": "f", ">f4": "f", "<f8": "d"}[descr]
    endian = ">" if descr.startswith(">") else "<"
    data = struct.pack(endian + code * len(values), *values)
    Path(path).write_bytes(
        b"\x93NUMPY\x01\x00" + struct.pack("<H", len(header))
        + header.encode("latin1") + data)


def _mat_el(mtype, payload, endian="<"):
    pad = (-len(payload)) % 8
    return struct.pack(endian + "II", mtype, len(payload)) + payload + b"\x00" * pad


def write_mat_nd(path, name, dims, flat, endian="<", compressed=False):
    """Write a MAT v5 file with an N-D double matrix (column-major flat)."""
    body = (
        _mat_el(6, struct.pack(endian + "II", 0, 6), endian)          # flags, class double
        + _mat_el(5, struct.pack(endian + "i" * len(dims), *dims), endian)  # dims
        + _mat_el(1, name.encode(), endian)                           # name
        + _mat_el(9, struct.pack(endian + "d" * len(flat), *flat), endian)  # data
    )
    element = _mat_el(14, body, endian)
    if compressed:
        element = _mat_el(15, zlib.compress(element), endian)
    header = b"MATLAB 5.0 MAT-file, hand-built test fixture".ljust(116) \
        + b"\x00" * 8 + struct.pack(endian + "H", 0x0100) \
        + (b"IM" if endian == "<" else b"MI")
    Path(path).write_bytes(header + element)


def write_mat(path, name, rows, endian="<", compressed=False):
    """Write a tiny MAT v5 file by hand (spec bytes, not via the reader)."""
    r, c = len(rows), len(rows[0])
    flat = [rows[i][j] for j in range(c) for i in range(r)]  # MATLAB: column-major
    write_mat_nd(path, name, (r, c), flat, endian=endian,
                 compressed=compressed)


class NpyReaderTests(unittest.TestCase):
    def test_reads_2d_float32(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.npy"
            write_npy(p, [1.0, 2.0, 3.0, 4.0], (2, 2))
            self.assertEqual(datasets.read_npy(p), [[1.0, 2.0], [3.0, 4.0]])

    def test_reads_big_endian_and_1d(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.npy"
            write_npy(p, [1.5, -2.5], (2,), descr=">f4")
            self.assertEqual(datasets.read_npy(p), [[1.5, -2.5]])

    def test_rejects_fortran_order(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.npy"
            write_npy(p, [1.0, 2.0, 3.0, 4.0], (2, 2), fortran=True)
            with self.assertRaises(ValueError):
                datasets.read_npy(p)

    def test_rejects_non_npy_and_truncated(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.npy"
            p.write_bytes(b"not npy at all")
            with self.assertRaises(ValueError):
                datasets.read_npy(p)
            write_npy(p, [1.0, 2.0], (2,))
            p.write_bytes(p.read_bytes()[:-2])
            with self.assertRaises(ValueError):
                datasets.read_npy(p)


class ConvertTests(unittest.TestCase):
    def test_jsonl_rows(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.jsonl"
            p.write_text("\n".join([
                json.dumps({"ts": 1.0, "amplitudes": [1, 2, 3],
                            "phases": [0.1, 0.2, 0.3], "rssi": -50,
                            "node_id": 2, "activity": "walk"}),
                "junk",
                json.dumps({"ts": 2.0, "amplitudes": [4, 5]}),
            ]) + "\n", encoding="utf-8")
            rows = datasets.convert(str(p), "jsonl", label_col="activity",
                                    dataset="mm-fi")
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["phases"], [0.1, 0.2, 0.3])
            self.assertEqual(rows[0]["label"], "walk")
            self.assertEqual(rows[0]["dataset"], "mm-fi")
            self.assertNotIn("phases", rows[1])   # absent, not invented
            self.assertNotIn("rssi", rows[1])

    def test_amp_prefix_fallback_and_separators(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.jsonl"
            p.write_text(json.dumps({"ts": 0.0, "amp_0": 1, "amp_1": 2,
                                     "amp_2": 3}) + "\n", encoding="utf-8")
            rows = datasets.convert(str(p), "jsonl")
            self.assertEqual(rows[0]["amplitudes"], [1.0, 2.0, 3.0])
        self.assertEqual(datasets._parse_list("1;2;3"), [1.0, 2.0, 3.0])
        self.assertEqual(datasets._parse_list("[1, 2, 3]"), [1.0, 2.0, 3.0])

    def test_csv_columns_and_label(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.csv"
            p.write_text("ts,amplitudes,rssi,activity\n"
                         "10.5,\"1 2 3\",-44,sit\n", encoding="utf-8")
            rows = datasets.convert(str(p), "csv", label_col="activity")
            self.assertEqual(rows[0]["ts"], 10.5)
            self.assertEqual(rows[0]["amplitudes"], [1.0, 2.0, 3.0])
            self.assertEqual(rows[0]["label"], "sit")

    def test_json_wrapper_and_ts_synthesis(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.json"
            p.write_text(json.dumps({"frames": [
                {"amplitudes": [1, 2]}, {"amplitudes": [3, 4]}]}),
                encoding="utf-8")
            rows = datasets.convert(str(p), "json", fs=2.0)
            self.assertEqual([r["ts"] for r in rows], [0.0, 0.5])

    def test_limit(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.jsonl"
            p.write_text("\n".join(json.dumps({"ts": float(i), "amplitudes": [1, 2]})
                                   for i in range(10)) + "\n", encoding="utf-8")
            self.assertEqual(len(datasets.convert(str(p), "jsonl", limit=3)), 3)

    def test_npy_without_fs_fails_loudly(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.npy"
            write_npy(p, [1.0, 2.0], (2,))
            with self.assertRaises(ValueError):
                datasets.convert(str(p), "npy")
            self.assertEqual(len(datasets.convert(str(p), "npy", fs=2.0)), 1)

    def test_strict_mode_fails_on_malformed_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.jsonl"
            p.write_text('{"ts": 0, "amplitudes": [1, 2]}\nnot json\n',
                         encoding="utf-8")
            self.assertEqual(len(datasets.convert(str(p), "jsonl")), 1)
            with self.assertRaises(ValueError):
                datasets.convert(str(p), "jsonl", strict=True)

    def test_stats_counts_kept_and_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "rows.jsonl"
            p.write_text("\n".join([
                json.dumps({"ts": 0, "amplitudes": [1, 2]}),
                json.dumps({"ts": 1, "amplitudes": [1]}),   # too short
                json.dumps({"ts": 2, "amplitudes": [3, 4]}),
            ]) + "\n", encoding="utf-8")
            stats = {}
            rows = datasets.convert(str(p), "jsonl", stats=stats)
            self.assertEqual(len(rows), 2)
            self.assertEqual((stats["read"], stats["kept"], stats["skipped"]),
                             (3, 2, 1))

    def test_iq_columns_become_amplitude_and_phase(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "iq.csv"
            p.write_text("timestamp,real-0,imag-0,real-1,imag-1\n"
                         "5.0,3,4,0,-2\n", encoding="utf-8")
            rows = datasets.convert(str(p), "csv", ts_col="timestamp",
                                    real_prefix="real-", imag_prefix="imag-")
            self.assertEqual(rows[0]["ts"], 5.0)
            self.assertAlmostEqual(rows[0]["amplitudes"][0], 5.0)
            self.assertAlmostEqual(rows[0]["phases"][0], math.atan2(4, 3))
            self.assertAlmostEqual(rows[0]["amplitudes"][1], 2.0)
            self.assertAlmostEqual(rows[0]["phases"][1], -math.pi / 2)

    def test_suffixed_iq_columns_become_amplitude_and_phase(self):
        # Nexmon / csiread-style export: csi1-0-real, csi1-0-imag, ...
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "monostatic.csv"
            p.write_text("unix_timestamp,csi1-0-real,csi1-0-imag,"
                         "csi1-1-real,csi1-1-imag\n"
                         "1762433002.208,3,4,0,-2\n", encoding="utf-8")
            rows = datasets.convert(str(p), "csv", ts_col="unix_timestamp",
                                    real_prefix="csi1-", imag_prefix="csi1-")
            self.assertEqual(rows[0]["ts"], 1762433002.208)
            self.assertEqual(rows[0]["amplitudes"], [5.0, 2.0])
            self.assertAlmostEqual(rows[0]["phases"][0], math.atan2(4, 3))
            self.assertAlmostEqual(rows[0]["phases"][1], -math.pi / 2)

    def test_empty_dataset_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "empty.jsonl"
            p.write_text("", encoding="utf-8")
            self.assertEqual(
                datasets.main(["--input", str(p), "--format", "jsonl"]), 1)

    def test_cli_writes_output_and_tags_dataset(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "rows.jsonl"
            src.write_text(json.dumps({"amplitudes": [1, 2], "ts": 0.0}) + "\n",
                           encoding="utf-8")
            out = Path(td) / "frames.jsonl"
            rc = datasets.main(["--input", str(src), "--format", "jsonl",
                                "--dataset", "ut-har", "--out", str(out)])
            self.assertEqual(rc, 0)
            row = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(row["dataset"], "ut-har")

    def test_unknown_dataset_exits_2(self):
        self.assertEqual(datasets.main(
            ["--input", "x", "--format", "jsonl", "--dataset", "nope"]), 2)


class MatReaderTests(unittest.TestCase):
    def test_reads_2d_matrix_column_major(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.mat"
            write_mat(p, "CSIamp", [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
            entry = datasets.read_mat(p)["CSIamp"]
            self.assertEqual(entry[0], (2, 3))
            self.assertEqual(datasets.mat_2d(entry),
                             [[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])

    def test_reads_compressed_and_big_endian(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.mat"
            write_mat(p, "x", [[1.5], [2.5]], compressed=True)
            self.assertEqual(datasets.mat_2d(datasets.read_mat(p)["x"]),
                             [[1.5], [2.5]])
            p2 = Path(td) / "c.mat"
            write_mat(p2, "y", [[7.0, 8.0]], endian=">")
            self.assertEqual(datasets.mat_2d(datasets.read_mat(p2)["y"]),
                             [[7.0, 8.0]])

    def test_iter_mat_key_and_transpose(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.mat"
            write_mat(p, "v", [[1.0], [2.0], [3.0]])
            rows = list(datasets._iter_mat(p, key="v", transpose=True))
            self.assertEqual(rows, [{"amplitudes": [1.0, 2.0, 3.0]}])
            with self.assertRaises(ValueError):
                list(datasets._iter_mat(p, key="nope"))

    def test_nd_arrays_need_an_explicit_slice(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "n.mat"
            write_mat_nd(p, "z", (2, 2, 2), list(range(8)))
            self.assertEqual(datasets.read_mat(p)["z"][0], (2, 2, 2))
            with self.assertRaises(ValueError):
                list(datasets._iter_mat(p, key="z"))
            rows = list(datasets._iter_mat(p, key="z", slice_spec=(2, 1)))
            self.assertEqual([r["amplitudes"] for r in rows],
                             [[4.0, 6.0], [5.0, 7.0]])

    def test_read_mat_skips_non_numeric_variables(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.mat"
            write_mat(p, "num", [[1.0, 2.0]])
            char_body = (_mat_el(6, struct.pack("<II", 0, 4))       # class char
                         + _mat_el(5, struct.pack("<ii", 1, 3))
                         + _mat_el(1, b"txt")
                         + _mat_el(4, "abc".encode("utf-16-le")))
            p.write_bytes(p.read_bytes() + _mat_el(14, char_body))
            data = datasets.read_mat(p)
            self.assertIn("num", data)
            self.assertNotIn("txt", data)

    def test_rejects_non_mat(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "e.mat"
            p.write_bytes(b"not a mat file at all")
            with self.assertRaises(ValueError):
                datasets.read_mat(p)


if __name__ == "__main__":
    unittest.main()
