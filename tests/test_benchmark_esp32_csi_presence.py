"""Tests for ESP32-CSI-Tool CSV presence benchmark (synthetic fixtures)."""

import csv
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import benchmark_esp32_csi_presence as bp


def _write_csv(path, kind, n=250, fs=100.0, n_pairs=32):
    fieldnames = ["type", "id", "mac", "rssi", "rate", "sig_mode", "mcs",
                  "bandwidth", "smoothing", "not_sounding", "aggregation",
                  "stbc", "fec_coding", "sgi", "noise_floor", "ampdu_cnt",
                  "channel", "secondary_channel", "local_timestamp", "ant",
                  "sig_len", "rx_state", "len", "first_word", "csi_data"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for i in range(n):
            t = i / fs
            csi = []
            for j in range(n_pairs):
                if kind == "empty":
                    amp = 20.0 + 0.01 * math.sin(j + i * 0.01)
                else:
                    amp = 20.0 + (8.0 * math.sin(2 * math.pi * 1.2 * t + j)
                                  if j % 4 == 0 else 0.05 * math.sin(j))
                # spread amp across I/Q
                csi.append(int(round(amp * math.cos(j * 0.3))))
                csi.append(int(round(amp * math.sin(j * 0.3))))
            row = {k: "" for k in fieldnames}
            row.update({
                "type": "CSI_DATA", "id": str(i), "mac": "aa:bb:cc:dd:ee:ff",
                "rssi": "-50", "local_timestamp": str(int(t * 1_000_000)),
                "csi_data": json.dumps(csi),
            })
            w.writerow(row)


class BenchmarkEsp32CsiPresenceTests(unittest.TestCase):
    def test_motion_separates_from_empty(self):
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "b.csv"
            walk = Path(td) / "w.csv"
            _write_csv(empty, "empty", n=500)
            _write_csv(walk, "motion", n=500)
            report = bp.evaluate_cases(str(empty), [("walking", str(walk))],
                                       default_fs=100.0, warmup_s=0.5, window=64,
                                       analysis_seconds=2.0)
            self.assertEqual(report["tier"], "benchmark")
            self.assertEqual(report["source_format"], "esp32-csi-tool-csv")
            # Motion case should show clearly more motion energy than empty.
            self.assertGreater(report["cases"][0]["motion"]["max"],
                               report["baseline"]["p95"] + 0.01)
            self.assertGreater(report["cases"][0]["motion"]["mean"],
                               report["baseline"]["mean"])

    def test_empty_vs_empty_fails(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a.csv"
            b = Path(td) / "b.csv"
            _write_csv(a, "empty")
            _write_csv(b, "empty")
            report = bp.evaluate_cases(str(a), [("empty2", str(b))],
                                       default_fs=100.0, warmup_s=0.5, window=64)
            self.assertFalse(report["pass"])

    def test_negative_local_timestamp_and_data_column(self):
        # Wallhack-style: column name 'data', negative local_timestamp.
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.csv"
            fieldnames = ["type","id","mac","rssi","rate","sig_mode","mcs","bandwidth",
                          "smoothing","not_sounding","aggregation","stbc","fec_coding","sgi",
                          "noise_floor","ampdu_cnt","channel","secondary_channel",
                          "local_timestamp","ant","sig_len","rx_state","len","first_word","data"]
            with open(p, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames)
                w.writeheader()
                for i in range(300):
                    csi = []
                    for j in range(32):
                        amp = 20.0 + (5.0 * math.sin(2 * math.pi * 1.0 * i / 100 + j) if j % 4 == 0 else 0.1)
                        csi += [int(round(amp * math.cos(j * 0.3))), int(round(amp * math.sin(j * 0.3)))]
                    row = {k: "" for k in fieldnames}
                    row.update({"type":"CSI_DATA","id":str(i),"mac":"aa","rssi":"-50",
                                "local_timestamp": str(-2_000_000_000 + i * 10000),
                                "data": json.dumps(csi)})
                    w.writerow(row)
            series, n = bp.motion_series_csv(str(p), default_fs=100.0, warmup_s=0.5, window=64)
            self.assertEqual(n, 300)
            self.assertGreater(len(series), 100)


if __name__ == "__main__":
    unittest.main()
