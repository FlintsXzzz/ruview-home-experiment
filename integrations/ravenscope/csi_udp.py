"""ADR-018 CSI/UDP capture backend for RavenScope.

Destination: ``<raven-scope>/ravenscope/capture/csi_udp.py`` (drop-in; the
bundled ``apply.py`` copies it there and patches three call sites).

What it gives RavenScope
------------------------
RuView's ESP32-S3 firmware streams raw channel-state-information frames as
binary UDP datagrams (ADR-018). This backend binds that socket, decodes each
frame, and hands the engine one :class:`Sample` per tick where each "link"
is a *dB value derived from CSI amplitude* instead of an RSSI reading from a
scan. That is the whole difference: RSSI is one number per AP at ~1 Hz, CSI
is 64 subcarrier amplitudes per node at ~20 Hz, so the same DSP sees far more
signal per second.

Import path note
----------------
This file is written to live inside the ``ravenscope.capture`` package, so it
imports its seam relatively. It stays stdlib-only and never imports anything
from the ruview-home-experiment repo — a backend that reaches back into its
host repo could not be dropped into a plain RavenScope checkout.

Honesty contract (non-negotiable)
---------------------------------
CSI amplitude supports *motion energy* and nothing else here. Breathing,
heart rate, pose, identity and imaging stay locked: this module emits no such
field, and ``CSI_NOTE`` says so in the UI. Amplitude alone cannot resolve
range either (resolution is ``c/2B``: 7.5 m at 20 MHz), so no distance or
sector is derived — the engine patch suppresses the sector panel for this
backend because left/center/right from node order would be fabricated
geometry.
"""

from __future__ import annotations

import json
import math
import socket
import struct
import time
from typing import Dict, Iterable, List, Optional

try:  # inside the package (the normal case)
    from .base import CaptureBackend, Sample
except ImportError:  # flat import when capture/ is on sys.path (tests)
    from base import CaptureBackend, Sample

#: ADR-018 CSI frame magic (little-endian on the wire).
MAGIC = 0xC5110001
#: Vitals packet magic. Recognized only so it can be counted, never decoded.
VITALS_MAGIC = 0xC5110002
#: node_id u8 | n_antennas u8 | n_subcarriers u16 | freq_mhz u32 | seq u32 |
#: rssi i8 | noise_floor i8 | ppdu u8 | flags u8  (16 bytes after the magic)
HEADER_FMT = "<BBHIIbbBB"
HEADER_SIZE = 20
#: A node silent for this long stops contributing links.
STALE_SECONDS = 2.0
DEFAULT_BIND = "0.0.0.0"
DEFAULT_PORT = 5005

CSI_NOTE = (
    "CSI stream live — motion and presence only. Breathing, heart rate and "
    "pose stay locked: no validated extractor is wired in."
)


def amps_to_db(amplitudes: Iterable[float]) -> List[float]:
    """Linear CSI amplitude -> dB.

    The engine's DSP (``dsp.LinkProcessor``) models a link as a dBm-like level:
    it despikes the series, subtracts a slow baseline and turns the residual
    RMS into an energy in 0..1 relative to a calibrated noise floor. Raw
    amplitudes on the ESP32 run 0..181, which would saturate that ratio on
    every frame. ``20*log10`` puts them on the same scale as RSSI (~0..45 dB).
    """
    out = []
    for value in amplitudes:
        amp = float(value)
        out.append(20.0 * math.log10(amp if amp > 1.0 else 1.0))
    return out


def parse_frame(data: bytes) -> Optional[dict]:
    """Decode one ADR-018 datagram, or return ``None`` if it is not one.

    Never raises on hostile input: short, truncated, wrong-magic and
    zero-dimension frames all return ``None`` so a stray packet on the port
    cannot take the capture loop down.
    """
    if len(data) < HEADER_SIZE:
        return None
    if struct.unpack_from("<I", data, 0)[0] != MAGIC:
        return None
    node_id, n_ant, n_sub, freq, seq, rssi, noise, ppdu, flags = struct.unpack_from(
        HEADER_FMT, data, 4
    )
    if n_ant == 0 or n_sub == 0:
        return None
    n_pairs = n_ant * n_sub
    if len(data) < HEADER_SIZE + 2 * n_pairs:
        return None
    iq = struct.unpack_from("<%db" % (2 * n_pairs), data, HEADER_SIZE)
    amplitudes = []
    for k in range(n_sub):
        acc = 0.0
        for a in range(n_ant):
            base = (k * n_ant + a) * 2
            acc += math.hypot(iq[base], iq[base + 1])
        amplitudes.append(acc / n_ant)
    return {
        "node_id": node_id,
        "n_antennas": n_ant,
        "n_subcarriers": n_sub,
        "freq_mhz": freq,
        "seq": seq,
        "rssi": rssi,
        "noise_floor": noise,
        "ppdu": ppdu,
        "flags": flags,
        "amplitudes": amplitudes,
    }


def is_vitals(data: bytes) -> bool:
    """True for the 1 Hz vitals packet (counted, deliberately not decoded)."""
    return len(data) >= 4 and struct.unpack_from("<I", data, 0)[0] == VITALS_MAGIC


def links_for(frame: dict, granularity: str = "node") -> Dict[str, float]:
    """Map one decoded frame to ``{link_key: dB}``.

    ``node``       one key per node (``node3``), value = mean subcarrier dB.
                   This is the physically honest view: one preamble path
                   through the room per ESP32.
    ``subcarrier`` one key per (node, subcarrier) (``n3:sc17``). More links
                   means the Hampel/energy stage sees frequency-selective
                   fading too, which is more sensitive to a body moving
                   through the band — and much noisier. Off by default.
    """
    node = frame["node_id"]
    db = amps_to_db(frame["amplitudes"])
    if granularity == "subcarrier":
        return {"n%d:sc%d" % (node, k): v for k, v in enumerate(db)}
    if not db:
        return {}
    return {"node%d" % node: sum(db) / len(db)}


class CsiUdpBackend(CaptureBackend):
    """RavenScope capture backend fed by ESP32 CSI datagrams over UDP."""

    name = "csi"
    #: "rssi" for every stock backend; callers can branch on this.
    quantity = "csi"
    #: No physical bearing can be inferred from CSI amplitude -> no sectors.
    sectors = False

    def __init__(
        self,
        bind: str = DEFAULT_BIND,
        port: int = DEFAULT_PORT,
        granularity: str = "node",
        nodes: Optional[Iterable[int]] = None,
        stale_seconds: float = STALE_SECONDS,
        record_path: Optional[str] = None,
    ) -> None:
        if granularity not in ("node", "subcarrier"):
            raise ValueError(
                "granularity must be 'node' or 'subcarrier', got %r" % (granularity,)
            )
        self.granularity = granularity
        self.nodes = set(int(n) for n in nodes) if nodes else None
        self.stale_seconds = float(stale_seconds)
        self.bind = bind
        self.port = int(port)
        self.description = "ESP32 CSI over UDP %s:%d (%s) — ADR-018" % (
            bind,
            self.port,
            granularity,
        )
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass  # best effort; a smaller buffer only costs packet drops
        self._sock.bind((bind, self.port))
        self._sock.setblocking(False)
        # port 0 means "any free port": report the one we actually got
        self.port = self._sock.getsockname()[1]
        self.description = "ESP32 CSI over UDP %s:%d (%s) — ADR-018" % (
            bind,
            self.port,
            granularity,
        )
        self._seen: Dict[int, tuple] = {}  # node_id -> (frame, monotonic, wall)
        self.frames = 0
        self.dropped = 0
        self.ignored = 0
        self.vitals = 0
        self.last_error = ""
        self._record_path = record_path
        self._record_fh = None

    # -- capture contract --------------------------------------------------
    def available(self) -> bool:
        return self._sock is not None

    def read(self) -> Optional[Sample]:
        self._drain()
        now = time.monotonic()
        links: Dict[str, float] = {}
        ssids: Dict[str, str] = {}
        for node in list(self._seen):
            frame, seen_mono, _wall = self._seen[node]
            if now - seen_mono > self.stale_seconds:
                del self._seen[node]
                continue
            if self.nodes is not None and node not in self.nodes:
                continue
            node_links = links_for(frame, self.granularity)
            links.update(node_links)
            ssids.update({k: "ESP32 node %d" % node for k in node_links})
        if not links:
            return None
        return Sample(ts=time.time(), links=links, ssids=ssids, primary=None, unit="dB")

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass
        if self._record_fh is not None:
            try:
                self._record_fh.close()
            finally:
                self._record_fh = None

    # -- internals ---------------------------------------------------------
    def _drain(self) -> None:
        while True:
            try:
                data, _addr = self._sock.recvfrom(8192)
            except (BlockingIOError, InterruptedError):
                return
            except OSError as exc:  # closed socket, permission, ...
                self.last_error = str(exc)
                return
            if is_vitals(data):
                self.vitals += 1
                continue
            frame = parse_frame(data)
            if frame is None:
                self.dropped += 1
                continue
            if self.nodes is not None and frame["node_id"] not in self.nodes:
                self.ignored += 1
                continue
            wall = time.time()
            self._seen[frame["node_id"]] = (frame, time.monotonic(), wall)
            self.frames += 1
            self._record(frame, wall)

    def _record(self, frame: dict, wall: float) -> None:
        """Tee the frame as one JSONL row in scripts/scope.py's replay schema."""
        if not self._record_path:
            return
        if self._record_fh is None:
            try:
                self._record_fh = open(self._record_path, "a", encoding="utf-8")
            except OSError as exc:
                self.last_error = "record disabled: %s" % exc
                self._record_path = None
                return
        row = {
            "ts": round(wall, 6),
            "node_id": frame["node_id"],
            "amplitudes": [round(a, 3) for a in frame["amplitudes"]],
            "rssi": frame["rssi"],
            "noise": frame["noise_floor"],
        }
        try:
            self._record_fh.write(json.dumps(row, separators=(",", ":")) + "\n")
            self._record_fh.flush()
        except OSError as exc:
            self.last_error = "record stopped: %s" % exc
            self._record_path = None

    def stats(self) -> dict:
        """Diagnostics for the CLI banner and for tests."""
        return {
            "frames": self.frames,
            "dropped": self.dropped,
            "ignored": self.ignored,
            "vitals": self.vitals,
            "nodes": sorted(self._seen),
            "granularity": self.granularity,
            "last_error": self.last_error,
        }
