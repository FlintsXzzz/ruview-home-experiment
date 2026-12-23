"""Nexmon CSI pcap source (file-based: no hardware needed to read it).

Reads CSI captured from Broadcom WiFi chips with the Nexmon CSI extractor and
saved as a classic libpcap file (e.g. ``tcpdump -i wlan0 -w csi.pcap``). This
is the genuine "CSI from a laptop NIC" path: it needs no ESP32 and no extra
hardware beyond a NIC that Nexmon supports.

Packet layout (Ethernet capture)::

    pcap record header (16 B, endianness from the global header)
    Ethernet (14) + IPv4 (20, no options) + UDP (8)   -> 42 bytes
    Nexmon CSI header (18 bytes):
        magic u32 | src mac 6 | seq u16 | core/spatial u16 |
        chanspec u16 | chip version u16
    CSI payload: n_sc x (int16 real, int16 imag), little-endian

The frame is recognized by the Ethernet source MAC ``NEXMON`` (the extractor's
marker), as the reference implementation does. Only the int16 chip formats
(e.g. bcm4339, bcm43455c0) are decoded; float-encoded formats (bcm4358,
bcm4366c0) are rejected instead of guessed - export those with csiread.

Format verified against the MIT-licensed csiread implementation
(https://github.com/citysu/csiread) and reimplemented independently here.

Usage from Python::

    src = NexmonPcapCsiSource("csi.pcap")
    row = src.read_one()      # {"ts", "node_id", "amplitudes", "phases"}

or from the app: ``python3 -m wraith --csi-nexmon csi.pcap``.
"""

from __future__ import annotations

import math
import struct
import sys
from typing import List, Optional, Tuple

#: pcap magic -> (struct endianness, timestamp units per second)
_PCAP_MAGIC = {
    b"\xd4\xc3\xb2\xa1": ("<", 1e6),   # little-endian, microseconds
    b"\xa1\xb2\xc3\xd4": (">", 1e6),   # big-endian, microseconds
    b"\x4d\x3c\xb2\xa1": ("<", 1e9),   # little-endian, nanoseconds
    b"\xa1\xb2\x3c\x4d": (">", 1e9),   # big-endian, nanoseconds
}
_PCAPNG_MAGIC = b"\x0a\x0d\x0d\x0a"
_LINKTYPE_ETHERNET = 1
_NEXMON_HEADER = 18
_NEXMON_SRC_MAC = b"NEXMON"

#: Chips whose CSI payload is int16 (real, imag) pairs.
_INT16_CHIPS = ("4339", "43455c0", "int16")
#: Chips whose payload uses a float encoding this module refuses to guess.
_FLOAT_CHIPS = ("4358", "4366c0")


class NexmonPcapCsiSource:
    """Yields CSI rows from a Nexmon pcap capture (duck-types CsiSource)."""

    name = "csi:nexmon-pcap"
    synthetic = False

    def __init__(self, path: str, chip: str = "int16", stream=None):
        if chip in _FLOAT_CHIPS:
            raise ValueError(
                f"bcm{chip} uses a float CSI encoding that is not decoded here; "
                f"export it with csiread first")
        if chip not in _INT16_CHIPS:
            raise ValueError(
                f"unknown chip {chip!r}; supported int16 chips: "
                + ", ".join(_INT16_CHIPS))
        self.path = path
        self.chip = chip
        self.frames = 0
        self.subcarriers = 0
        # path "-" reads a live stream (e.g. `tcpdump -w - | ...`); a stream
        # argument lets tests inject bytes without touching stdin.
        if stream is not None:
            self._fh = stream
        elif path == "-":
            self._fh = sys.stdin.buffer
        else:
            self._fh = open(path, "rb")
        self._owns_fh = path != "-"
        try:
            self._endian, self._ts_div = self._read_global_header()
        except Exception:
            if self._owns_fh:
                self._fh.close()
            raise

    # -- pcap container ---------------------------------------------------
    def _read_global_header(self) -> Tuple[str, float]:
        head = self._fh.read(24)
        if len(head) < 24:
            raise ValueError("not a pcap file (too short)")
        if head[:4] == _PCAPNG_MAGIC:
            raise ValueError(
                "pcapng is not supported; convert with `editcap -F pcap in.pcapng out.pcap`")
        if head[:4] not in _PCAP_MAGIC:
            raise ValueError("not a classic pcap file")
        endian, ts_div = _PCAP_MAGIC[head[:4]]
        linktype = struct.unpack(endian + "I", head[20:24])[0]
        if linktype != _LINKTYPE_ETHERNET:
            raise ValueError(
                f"only Ethernet captures (linktype 1) are supported, got {linktype}")
        return endian, ts_div

    # -- rows -------------------------------------------------------------
    def read_one(self) -> Optional[dict]:
        while True:
            rec = self._fh.read(16)
            if len(rec) < 16:
                return None
            sec, frac, caplen, _wirelen = struct.unpack(
                self._endian + "IIII", rec)
            data = self._fh.read(caplen)
            if len(data) < caplen:
                return None
            row = self._parse_packet(sec + frac / self._ts_div, data)
            if row is not None:
                return row

    def _parse_packet(self, ts: float, data: bytes) -> Optional[dict]:
        if len(data) < 42:
            return None
        if data[6:12] != _NEXMON_SRC_MAC:
            return None
        if struct.unpack(">H", data[12:14])[0] != 0x0800:  # IPv4
            return None
        ip_off = 14
        ihl = (data[ip_off] & 0x0F) * 4
        if ihl < 20 or data[ip_off + 9] != 17:            # UDP
            return None
        payload = data[ip_off + ihl + 8:]
        if len(payload) < _NEXMON_HEADER + 8:
            return None

        _magic = struct.unpack_from("<I", payload, 0)[0]
        _src = payload[4:10]
        _seq, core_spatial, _chanspec, _chip = struct.unpack_from(
            "<HHHH", payload, 10)
        core = core_spatial & 0x7
        spatial = (core_spatial >> 3) & 0x7

        raw = payload[_NEXMON_HEADER:]
        n_sc = len(raw) // 4
        if n_sc < 2:
            return None
        amps: List[float] = []
        phases: List[float] = []
        for i in range(n_sc):
            re_v, im_v = struct.unpack_from("<hh", raw, i * 4)
            amps.append(math.hypot(re_v, im_v))
            phases.append(math.atan2(im_v, re_v))

        self.frames += 1
        self.subcarriers = n_sc
        # One link per MIMO chain: node_id = core*8 + spatial (0-23).
        return {"ts": ts, "node_id": core * 8 + spatial,
                "amplitudes": amps, "phases": phases}

    def close(self) -> None:
        if not self._owns_fh:
            return
        try:
            self._fh.close()
        except OSError:
            pass
