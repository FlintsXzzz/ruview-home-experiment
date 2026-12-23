"""Record a capture stream to JSONL and replay it later.

The file is one JSON object per line - a plain sample - so it is easy to
inspect, trim, diff, or hand-edit into a test fixture::

    {"ts": 1712345678.0, "links": {"AA:BB:CC:DD:EE:FF": -57.0},
     "ssids": {"AA:BB:CC:DD:EE:FF": "lab-ap"}, "primary": "AA:BB:CC:DD:EE:FF",
     "unit": "dBm"}

Replay reuses the original inter-sample timing (scaled by ``speed``) so the DSP
sees the same rhythm it saw live, while timestamps are re-stamped to *now* so
the state machine, SQLite log and dashboard behave exactly as in a live run.
This is the reproducible-demo and regression-test seam: record a room once,
then replay it anywhere with no radio.
"""

from __future__ import annotations

import json
import time
from typing import List, Optional

from .base import CaptureBackend, Sample


class RecordBackend(CaptureBackend):
    """Tee every sample from *inner* into a JSONL file, then pass it through."""

    def __init__(self, inner: CaptureBackend, path: str):
        self._inner = inner
        self.path = path
        self.name = inner.name
        self.quantity = inner.quantity
        self._fh = open(path, "a", encoding="utf-8")

    @property
    def description(self) -> str:
        return f"{self._inner.description} · recording → {self.path}"

    def available(self) -> bool:
        return self._inner.available()

    def read(self) -> Optional[Sample]:
        s = self._inner.read()
        if s is not None:
            try:
                self._fh.write(json.dumps({
                    "ts": s.ts,
                    "links": s.links,
                    "ssids": s.ssids,
                    "primary": s.primary,
                    "unit": s.unit,
                }) + "\n")
                self._fh.flush()
            except (OSError, TypeError):
                pass
        return s

    def close(self) -> None:
        try:
            self._fh.close()
        finally:
            self._inner.close()


class ReplayBackend(CaptureBackend):
    """Replay a JSONL recording made by :class:`RecordBackend`."""

    name = "replay"
    quantity = "rssi"

    def __init__(self, path: str, loop: bool = False, speed: float = 1.0):
        self.path = path
        self.loop = loop
        self.speed = max(0.01, float(speed))
        self.samples: List[dict] = self._load(path)
        self._i = 0
        self._t0: Optional[float] = None
        self._first_ts = 0.0

    @staticmethod
    def _load(path: str) -> List[dict]:
        out: List[dict] = []
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(rec, dict) and isinstance(rec.get("links"), dict):
                        out.append(rec)
        except OSError:
            return []
        return out

    def available(self) -> bool:
        return bool(self.samples)

    @property
    def description(self) -> str:
        return (f"Replay of {self.path} ({len(self.samples)} samples"
                f"{', looping' if self.loop else ''}, {self.speed:g}×)")

    def read(self) -> Optional[Sample]:
        while self.samples:
            if self._i >= len(self.samples):
                if not self.loop:
                    return None
                self._i = 0
                self._t0 = None
            rec = self.samples[self._i]
            self._i += 1
            if self._t0 is None:
                self._t0 = time.time()
                self._first_ts = float(rec.get("ts") or 0.0)
            target = (float(rec.get("ts") or self._first_ts) - self._first_ts) / self.speed
            wait = target - (time.time() - self._t0)
            if wait > 0:
                time.sleep(min(wait, 5.0))
            links = {}
            for k, v in (rec.get("links") or {}).items():
                try:
                    links[str(k)] = float(v)
                except (TypeError, ValueError):
                    continue
            if not links:
                continue  # skip empty records without recursing
            return Sample(
                ts=time.time(),
                links=links,
                ssids={str(k): str(v) for k, v in (rec.get("ssids") or {}).items()},
                primary=rec.get("primary"),
                unit=rec.get("unit") or "dBm",
            )
        return None
