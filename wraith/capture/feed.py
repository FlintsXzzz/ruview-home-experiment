"""External radio feed over UDP (JSON datagrams).

Lets CSI/RSSI-capable hardware - an ESP32 CSI node, a Raspberry Pi, another
laptop - push measurements into Wraith without touching the sensing core.
Each datagram is JSON, either a single measurement::

    {"bssid": "AA:BB:CC:DD:EE:FF", "rssi": -57, "ssid": "lab-ap"}

or a batched frame::

    {"links": {"AA:BB:CC:DD:EE:FF": -57}, "ssids": {"AA:BB:CC:DD:EE:FF": "lab-ap"}}

The backend keeps the latest value per link and expires links that stop
arriving after ``ttl`` seconds. It is deliberately transport-simple: anything
that can send a UDP packet can drive it (a microcontroller, netcat, a shell).
Malformed datagrams are ignored, never fatal.
"""

from __future__ import annotations

import json
import socket
import time
from typing import Dict, Optional

from .base import CaptureBackend, Sample


class LinkIngest:
    """Latest-value store for externally pushed links, with TTL expiry."""

    def __init__(self, ttl: float = 10.0):
        self.ttl = max(1.0, float(ttl))
        self.links: Dict[str, float] = {}
        self.ssids: Dict[str, str] = {}
        self.last: Dict[str, float] = {}

    def feed(self, frame, now: float) -> int:
        """Ingest one frame (dict). Returns how many links it updated."""
        if not isinstance(frame, dict):
            return 0
        links = frame.get("links")
        if isinstance(links, dict):
            ssids = frame.get("ssids") or {}
            n = 0
            for k, v in links.items():
                if self._set(k, v, ssids.get(k, ""), now):
                    n += 1
            return n
        bssid = frame.get("bssid") or frame.get("mac") or frame.get("ap")
        rssi = frame.get("rssi", frame.get("dbm", frame.get("signal")))
        if bssid is not None and rssi is not None:
            return 1 if self._set(bssid, rssi, frame.get("ssid", ""), now) else 0
        return 0

    def _set(self, bssid, rssi, ssid, now: float) -> bool:
        try:
            val = float(rssi)
        except (TypeError, ValueError):
            return False
        key = str(bssid).strip().upper()
        if not key:
            return False
        self.links[key] = val
        self.last[key] = now
        if ssid:
            self.ssids[key] = str(ssid)
        return True

    def expire(self, now: float) -> int:
        dead = [k for k, t in self.last.items() if now - t > self.ttl]
        for k in dead:
            self.links.pop(k, None)
            self.ssids.pop(k, None)
            self.last.pop(k, None)
        return len(dead)

    def sample(self, now: float) -> Optional[Sample]:
        self.expire(now)
        if not self.links:
            return None
        # No notion of a "connected" AP on an external feed.
        return Sample(ts=now, links=dict(self.links),
                      ssids=dict(self.ssids), primary=None, unit="dBm")


class UdpFeedBackend(CaptureBackend):
    name = "udp"
    description = "UDP JSON feed (external radio nodes)"
    quantity = "rssi"

    def __init__(self, port: int = 5005, host: str = "0.0.0.0",
                 ttl: float = 10.0):
        self.port = int(port)
        self.host = host
        self.ingest = LinkIngest(ttl)
        self._sock: Optional[socket.socket] = None

    def available(self) -> bool:
        if self._sock is not None:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self.host, self.port))
            sock.setblocking(False)
        except OSError:
            return False
        self._sock = sock
        self.description = (f"UDP feed on {self.host}:{self.port} "
                            f"(JSON RSSI frames)")
        return True

    @property
    def bound_port(self) -> Optional[int]:
        if self._sock is None:
            return None
        return self._sock.getsockname()[1]

    def _drain(self) -> int:
        if self._sock is None:
            return 0
        n = 0
        now = time.time()
        while True:
            try:
                data, _addr = self._sock.recvfrom(65535)
            except (BlockingIOError, InterruptedError, OSError):
                break
            text = data.decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except ValueError:
                continue
            frames = payload if isinstance(payload, list) else [payload]
            for f in frames:
                n += self.ingest.feed(f, now)
        return n

    def read(self) -> Optional[Sample]:
        if self._sock is None:
            return None
        self._drain()
        return self.ingest.sample(time.time())

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
