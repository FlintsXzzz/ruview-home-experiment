"""Local web server (stdlib only).

Serves the single-file dashboard and its data endpoints:

  GET /                        -> dashboard
  GET /api/state               -> current snapshot (JSON)
  GET /api/history[?seconds=]  -> recent motion track + events + occupancy heatmap
  GET /api/stream              -> Server-Sent Events: live snapshots + events
  GET /api/export?kind=&format= -> CSV/JSON download of logged samples or events
  GET /metrics                 -> Prometheus text exposition

No framework, no websockets - just http.server + SSE, so it runs anywhere
Python runs. It binds to localhost by default; nothing is sent off-machine.
"""

from __future__ import annotations

import csv
import io
import json
import os
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from . import __version__
from .engine import SensingEngine
from .metrics import render as render_metrics
from .store import Store

_WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
_MAX_SSE_CLIENTS = 16
_SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy",
     "default-src 'self'; style-src 'self' 'unsafe-inline'; "
     "script-src 'self' 'unsafe-inline'; img-src 'self' data:; "
     "connect-src 'self'; frame-ancestors 'none'"),
)


class _Handler(BaseHTTPRequestHandler):
    engine: SensingEngine = None       # set on the server class
    store: Optional[Store] = None
    protocol_version = "HTTP/1.1"
    server_version = "Wraith"
    sys_version = ""

    def log_message(self, *args):       # silence default logging
        pass

    def _host_ok(self) -> bool:
        """Reject Host values that don't belong to this server.

        The dashboard has no auth, so on loopback this is the only thing
        stopping a DNS-rebinding page from reading occupancy data. When bound
        to a wildcard/other address, any Host is accepted (the operator chose
        to expose it).
        """
        host = (self.headers.get("Host") or "").strip()
        if not host or self.server is None:
            return True
        try:
            hostname = (urlsplit("//" + host).hostname or "").lower()
        except ValueError:
            return False
        if hostname in ("localhost", "127.0.0.1", "::1"):
            return True
        bound = (getattr(self.server, "server_address", None) or ("",))[0]
        return bound in ("0.0.0.0", "::", "") or hostname == str(bound).lower()

    def _send(self, code, body: bytes, ctype="application/json",
              extra_headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, val in _SECURITY_HEADERS:
            self.send_header(key, val)
        for key, val in extra_headers:
            self.send_header(key, val)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b'{"error":"forbidden host"}')
        parts = urlsplit(self.path)
        path = parts.path
        q = parse_qs(parts.query)
        if path in ("/", "/index.html"):
            return self._serve_file("index.html", "text/html; charset=utf-8")
        if path == "/api/state":
            return self._send(200, json.dumps(self.engine.get_snapshot()).encode())
        if path == "/api/history":
            return self._history(q)
        if path == "/api/stream":
            return self._stream()
        if path == "/api/export":
            return self._export(q)
        if path == "/metrics":
            return self._metrics()
        self._send(404, b'{"error":"not found"}')

    def _serve_file(self, name, ctype):
        fp = os.path.join(_WEB_DIR, name)
        try:
            with open(fp, "rb") as f:
                self._send(200, f.read(), ctype)
        except OSError:
            self._send(404, b"missing asset")

    @staticmethod
    def _seconds(q, default: float, lo: float, hi: float) -> float:
        try:
            val = float((q.get("seconds") or [default])[0])
        except (TypeError, ValueError):
            val = default
        return max(lo, min(val, hi))

    def _history(self, q):
        secs = self._seconds(q, 900.0, 30.0, 86400.0)
        out = {"seconds": secs, "samples": [], "events": [], "occupancy": []}
        if self.store:
            out["samples"] = [
                {"ts": ts, "energy": e, "state": s, "z": z}
                for (ts, e, s, z) in self.store.recent_samples(secs)
            ]
            out["events"] = [
                {"ts": ts, "kind": k, "detail": d}
                for (ts, k, d) in self.store.recent_events(40)
            ]
            out["occupancy"] = self.store.occupancy_by_hour(7)
        self._send(200, json.dumps(out).encode())

    def _export(self, q):
        kind = (q.get("kind") or ["samples"])[0].lower()
        fmt = (q.get("format") or ["json"])[0].lower()
        if kind not in ("samples", "events") or fmt not in ("csv", "json"):
            return self._send(400, b'{"error":"kind=samples|events, '
                                    b'format=csv|json"}')
        rows = []
        if self.store:
            if kind == "samples":
                secs = self._seconds(q, 0.0, 0.0, 365 * 86400.0) or None
                rows = self.store.export_samples(secs)
                cols = ["ts", "energy", "state", "n_links", "z"]
            else:
                rows = self.store.export_events()
                cols = ["id", "ts", "kind", "detail"]
        if fmt == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(cols)
            writer.writerows(rows)
            body = buf.getvalue().encode()
            ctype = "text/csv; charset=utf-8"
        else:
            body = json.dumps([dict(zip(cols, r)) for r in rows]).encode()
            ctype = "application/json"
        self._send(200, body, ctype, extra_headers=(
            ("Content-Disposition",
             f'attachment; filename="wraith-{kind}.{fmt}"'),))

    def _metrics(self):
        body = render_metrics(
            self.engine.get_snapshot(),
            self.store.stats() if self.store else None,
            uptime=getattr(self.engine, "uptime", 0.0),
            version=__version__,
        ).encode()
        self._send(200, body, "text/plain; version=0.0.4; charset=utf-8")

    def _stream(self):
        slots = getattr(self.server, "sse_slots", None)
        if slots is not None and not slots.acquire(blocking=False):
            return self._send(503, b'{"error":"too many stream clients"}')

        q: "queue.Queue[dict]" = queue.Queue(maxsize=100)

        def listener(payload: dict):
            try:
                q.put_nowait(payload)
            except queue.Full:
                pass

        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            for key, val in _SECURITY_HEADERS:
                self.send_header(key, val)
            self.end_headers()
            # A client that stops reading must not pin this thread forever:
            # writes time out and the stream closes.
            try:
                self.connection.settimeout(30.0)
            except OSError:
                pass

            # Take the prime *before* subscribing, then write it. Everything
            # queued afterwards is newer, so the UI can never jump backwards.
            prime = self.engine.get_snapshot()
            self.engine.add_listener(listener)
            try:
                self._sse_write(prime)
            except Exception:
                pass

            stop = getattr(self.server, "stop_event", None)
            last_ping = time.time()
            while not (stop is not None and stop.is_set()):
                try:
                    payload = q.get(timeout=1.0)
                    self._sse_write(payload)
                except queue.Empty:
                    if time.time() - last_ping > 10:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
                        last_ping = time.time()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.engine.remove_listener(listener)
            if slots is not None:
                try:
                    slots.release()
                except ValueError:
                    pass
            self.close_connection = True

    def _sse_write(self, payload: dict):
        ev = "event" if "_event" in payload else "state"
        data = json.dumps(payload)
        self.wfile.write(f"event: {ev}\ndata: {data}\n\n".encode())
        self.wfile.flush()


def make_server(engine: SensingEngine, store: Optional[Store],
                host: str = "127.0.0.1", port: int = 8731) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (_Handler,),
                   {"engine": engine, "store": store})
    httpd = ThreadingHTTPServer((host, port), handler)
    httpd.daemon_threads = True
    # Lets SSE workers exit cleanly on shutdown and caps how many can attach.
    httpd.stop_event = threading.Event()
    httpd.sse_slots = threading.BoundedSemaphore(_MAX_SSE_CLIENTS)
    return httpd
