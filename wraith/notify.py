"""Fire-and-forget webhook notifications for state transitions and anomalies.

Wraith is local-only; this is an opt-in way to hand the *events* (never raw
signals, never packet contents) to something else - Home Assistant, n8n,
Node-RED, a Discord/Slack relay. Delivery runs on a background thread with a
bounded queue so a slow or dead endpoint can never stall sensing.

Only ``http(s)`` URLs are accepted. Payloads are the same JSON events the
dashboard receives, e.g.::

    {"_event": "transition", "detail": "EMPTY->MOTION", "ts": 1712345678.0}
"""

from __future__ import annotations

import json
import queue
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterable, List, Optional


class WebhookNotifier:
    def __init__(self, urls: Iterable[str], timeout: float = 2.5,
                 max_queue: int = 256):
        self.urls: List[str] = [u for u in (urls or ()) if self._valid(u)]
        self.timeout = timeout
        self.delivered = 0
        self.failed = 0
        self._lock = threading.Lock()
        self._q: "queue.Queue[dict]" = queue.Queue(maxsize=max(1, max_queue))
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        if self.urls:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    @staticmethod
    def _valid(url: str) -> bool:
        try:
            parts = urllib.parse.urlsplit(url)
        except ValueError:
            return False
        return parts.scheme in ("http", "https") and bool(parts.netloc)

    def __call__(self, payload: dict) -> None:
        """Engine listener: queue event payloads, ignore state snapshots."""
        if "_event" not in payload or not self.urls:
            return
        try:
            self._q.put_nowait(payload)
        except queue.Full:
            with self._lock:
                self.failed += 1

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                payload = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            body = json.dumps(payload, separators=(",", ":")).encode()
            for url in self.urls:
                req = urllib.request.Request(
                    url, data=body, method="POST",
                    headers={"Content-Type": "application/json",
                             "User-Agent": "Wraith"})
                ok = False
                try:
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        resp.read(1024)
                    ok = True
                except (urllib.error.URLError, OSError, ValueError):
                    ok = False
                with self._lock:
                    if ok:
                        self.delivered += 1
                    else:
                        self.failed += 1

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.timeout + 0.5)
