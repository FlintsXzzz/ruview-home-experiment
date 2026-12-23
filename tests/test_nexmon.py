"""Tests for the Nexmon pcap CSI source (hand-built pcap fixtures only)."""

import math
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wraith.capture.nexmon import NexmonPcapCsiSource


def _pcap_bytes(packets, linktype=1, endian="<", nsec=False):
    """Classic pcap bytes, built independently of the reader."""
    magic = {(True, "<"): b"\x4d\x3c\xb2\xa1", (True, ">"): b"\xa1\xb2\x3c\x4d",
             (False, "<"): b"\xd4\xc3\xb2\xa1", (False, ">"): b"\xa1\xb2\xc3\xd4"}[
                 (nsec, endian)]
    blob = magic + struct.pack(endian + "HHiIII", 2, 4, 0, 0, 65535, linktype)
    for ts_sec, ts_frac, data in packets:
        blob += struct.pack(endian + "IIII", ts_sec, ts_frac, len(data), len(data))
        blob += data
    return blob


def _pcap(path, packets, linktype=1, endian="<", nsec=False):
    Path(path).write_bytes(_pcap_bytes(packets, linktype, endian, nsec))


def _eth_ip_udp(payload, src_mac=b"NEXMON"):
    eth = b"\xaa\xbb\xcc\xdd\xee\xff" + src_mac + b"\x08\x00"
    ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 0, 0, 0, 64, 17, 0,
                     b"\x0a\x00\x00\x01", b"\x0a\x00\x00\x02")
    udp = struct.pack(">HHHH", 5000, 5500, 8 + len(payload), 0)
    return eth + ip + udp + payload


def _csi_payload(pairs, core=1, spatial=2, seq=7):
    header = (struct.pack("<I", 0x11111111) + b"\x00\x11\x22\x33\x44\x55"
              + struct.pack("<HHHH", seq, (spatial << 3) | core, 0x1001, 0x0081))
    body = b"".join(struct.pack("<hh", re_v, im_v) for re_v, im_v in pairs)
    return header + body


class NexmonPcapTests(unittest.TestCase):
    PAIRS = [(3, 4), (0, -2), (-5, 12)]

    def _read_all(self, path, **kw):
        src = NexmonPcapCsiSource(path, **kw)
        try:
            rows = []
            while True:
                row = src.read_one()
                if row is None:
                    break
                rows.append(row)
            return rows, src
        finally:
            src.close()

    def test_parses_int16_pairs_and_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.pcap"
            _pcap(p, [(100, 500000, _eth_ip_udp(_csi_payload(self.PAIRS)))])
            rows, src = self._read_all(p)
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertAlmostEqual(row["ts"], 100.5)
            self.assertEqual(row["node_id"], 1 * 8 + 2)  # core*8 + spatial
            self.assertEqual(len(row["amplitudes"]), 3)
            self.assertAlmostEqual(row["amplitudes"][0], 5.0)   # hypot(3,4)
            self.assertAlmostEqual(row["phases"][0], math.atan2(4, 3))
            self.assertAlmostEqual(row["amplitudes"][1], 2.0)
            self.assertAlmostEqual(row["phases"][1], -math.pi / 2)
            self.assertEqual(src.frames, 1)
            self.assertEqual(src.subcarriers, 3)

    def test_skips_non_nexmon_and_non_ipv4(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "b.pcap"
            other_src = _eth_ip_udp(_csi_payload(self.PAIRS), src_mac=b"OTHER!")
            _pcap(p, [(1, 0, other_src)])
            rows, _src = self._read_all(p)
            self.assertEqual(rows, [])

    def test_big_endian_and_nanosecond_pcap(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.pcap"
            _pcap(p, [(1, 250_000_000, _eth_ip_udp(_csi_payload(self.PAIRS)))],
                  endian=">", nsec=True)
            rows, _src = self._read_all(p)
            self.assertAlmostEqual(rows[0]["ts"], 1.25)

    def test_rejects_non_ethernet_pcapng_and_float_chips(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "d.pcap"
            _pcap(p, [], linktype=127)  # radiotap
            with self.assertRaises(ValueError):
                NexmonPcapCsiSource(p)

            ng = Path(td) / "e.pcapng"
            ng.write_bytes(b"\x0a\x0d\x0d\x0a" + b"\x00" * 40)
            with self.assertRaises(ValueError):
                NexmonPcapCsiSource(ng)

            ok = Path(td) / "f.pcap"
            _pcap(ok, [])
            with self.assertRaises(ValueError):
                NexmonPcapCsiSource(ok, chip="4358")

    def test_truncated_record_returns_none(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "g.pcap"
            data = _eth_ip_udp(_csi_payload(self.PAIRS))
            _pcap(p, [(1, 0, data)])
            raw = p.read_bytes()
            p.write_bytes(raw[:-6])  # cut into the packet body
            rows, _src = self._read_all(p)
            self.assertEqual(rows, [])

    def test_malformed_payload_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "h.pcap"
            _pcap(p, [(1, 0, _eth_ip_udp(b"\x00" * 10))])  # too short
            rows, _src = self._read_all(p)
            self.assertEqual(rows, [])

    def test_reads_a_live_stream(self):
        import io

        blob = _pcap_bytes([(10, 0, _eth_ip_udp(_csi_payload(self.PAIRS)))])
        src = NexmonPcapCsiSource("-", stream=io.BytesIO(blob))
        try:
            row = src.read_one()
            self.assertIsNotNone(row)
            self.assertEqual(len(row["amplitudes"]), 3)
            self.assertIsNone(src.read_one())  # exhausted
        finally:
            src.close()


if __name__ == "__main__":
    unittest.main()
