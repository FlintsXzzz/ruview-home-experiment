"""Tests for the 0.2 integrations: Prometheus metrics, exports, webhooks and
engine snapshot hygiene.
"""

from __future__ import annotations

import io
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from wraith.capture import CaptureBackend, select_backend
from wraith.engine import SensingEngine
from wraith.metrics import render
from wraith.notify import WebhookNotifier
from wraith.server import _Handler
from wraith.store import Store


class _InMemorySocket:
    def __init__(self, raw_request: bytes):
        self._rfile = io.BytesIO(raw_request)
        self.wfile = io.BytesIO()

    def makefile(self, mode, *args, **kwargs):
        return self._rfile if "r" in mode else self.wfile

    def sendall(self, data: bytes):
        self.wfile.write(data)


def _dispatch_get(handler_cls, path: str) -> bytes:
    sock = _InMemorySocket(
        f"GET {path} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
    handler_cls(sock, ("127.0.0.1", 12345), None)
    return sock.wfile.getvalue()


def _body(raw: bytes) -> bytes:
    return raw.split(b"\r\n\r\n", 1)[1]


class MetricsTests(unittest.TestCase):
    def test_render_escapes_labels_and_exports_links(self):
        snap = {
            "energy": 0.5, "z": 4.2, "state": "MOTION", "n_links": 2,
            "n_reliable": 1, "calibrating": False, "calib_remaining": 0,
            "dwell": 3.0, "sectors": [0.1, 0.2, 0.3],
            "links": [{"bssid": "AA:BB", "ssid": 'we"ird\\name', "rssi": -55.0,
                       "energy": 0.4, "coherence": 0.5, "reliable": True,
                       "age": 1.5}],
            "backend": "simulate", "unit": "dBm",
        }
        txt = render(snap, {"samples": 10, "events": 2, "db_bytes": 4096},
                     uptime=12.0, version="0.2.0")
        self.assertIn("wraith_motion_energy 0.500000", txt)
        self.assertIn('wraith_state{state="MOTION"} 1', txt)
        self.assertIn('wraith_state{state="EMPTY"} 0', txt)
        self.assertIn('we\\"ird\\\\name', txt)
        self.assertIn("wraith_stored_samples 10", txt)
        self.assertIn('wraith_info{backend="simulate",unit="dBm",version="0.2.0"} 1', txt)

    def test_metrics_endpoint(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "m.db"))
            try:
                eng = SensingEngine(select_backend("simulate"), store=store,
                                    calibrate_seconds=0.0)
                eng._process(eng.backend.read(), calibrating=False)
                handler_cls = type("BoundHandler", (_Handler,),
                                   {"engine": eng, "store": store})
                raw = _dispatch_get(handler_cls, "/metrics")
                self.assertIn(b"200 OK", raw.splitlines()[0])
                body = _body(raw).decode()
                self.assertIn("wraith_motion_energy", body)
                self.assertIn('wraith_state{state="', body)
                self.assertIn("wraith_stored_samples", body)
            finally:
                store.close()


class ExportAndHistoryTests(unittest.TestCase):
    def test_export_csv_and_json(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "e.db"))
            now = time.time()
            store.log_sample(now - 5, 0.25, "STILL", 2, 0.5, min_interval=0)
            store.log_event(now - 4, "transition", "EMPTY->STILL")
            try:
                eng = SensingEngine(select_backend("simulate"))
                handler_cls = type("BoundHandler", (_Handler,),
                                   {"engine": eng, "store": store})

                raw = _dispatch_get(
                    handler_cls, "/api/export?kind=samples&format=csv")
                self.assertIn(b"Content-Disposition", raw)
                csv_body = _body(raw).decode()
                self.assertTrue(csv_body.startswith("ts,energy,state,n_links,z"))
                self.assertIn("STILL", csv_body)

                raw2 = _dispatch_get(
                    handler_cls, "/api/export?kind=events&format=json")
                events = json.loads(_body(raw2))
                self.assertEqual(events[0]["kind"], "transition")

                raw3 = _dispatch_get(handler_cls, "/api/export?kind=bogus")
                self.assertIn(b"400", raw3.splitlines()[0])
            finally:
                store.close()

    def test_history_seconds_are_bounded(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(os.path.join(td, "h.db"))
            try:
                eng = SensingEngine(select_backend("simulate"))
                handler_cls = type("BoundHandler", (_Handler,),
                                   {"engine": eng, "store": store})
                big = json.loads(_body(_dispatch_get(
                    handler_cls, "/api/history?seconds=999999999")))
                self.assertEqual(big["seconds"], 86400.0)
                bad = json.loads(_body(_dispatch_get(
                    handler_cls, "/api/history?seconds=nope")))
                self.assertEqual(bad["seconds"], 900.0)
            finally:
                store.close()

    def test_occupancy_by_hour_uses_rollup(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(os.path.join(td, "o.db"))
            try:
                now = time.time()
                lt = time.localtime(now)
                hour_start = time.mktime(
                    (lt.tm_year, lt.tm_mon, lt.tm_mday, lt.tm_hour, 0, 0,
                     lt.tm_wday, lt.tm_yday, -1))
                st.log_sample(hour_start + 10, 0.5, "MOTION", 1, 0.0, min_interval=0)
                st.log_sample(hour_start + 20, 0.7, "MOTION", 1, 0.0, min_interval=0)
                occ = st.occupancy_by_hour(1)
                self.assertEqual(len(occ), 24)
                self.assertAlmostEqual(occ[lt.tm_hour], 0.6, places=5)
            finally:
                st.close()

    def test_hourly_rollup_backfills_for_existing_logs(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "b.db")
            now = time.time()
            st = Store(path)
            st.log_sample(now - 30, 0.4, "MOTION", 1, 0.0, min_interval=0)
            st.close()

            # Simulate a database written before the rollup existed.
            con = sqlite3.connect(path)
            con.execute("DELETE FROM hourly")
            con.commit()
            con.close()

            st2 = Store(path)
            try:
                hour = time.localtime(now - 30).tm_hour
                self.assertAlmostEqual(st2.occupancy_by_hour(1)[hour], 0.4,
                                       places=5)
            finally:
                st2.close()


class WebhookTests(unittest.TestCase):
    def test_posts_events_to_local_endpoint(self):
        received = []

        class _Sink(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                received.append(json.loads(self.rfile.read(n)))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Sink)
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        notifier = None
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/hook"
            notifier = WebhookNotifier([url])
            notifier({"_event": "transition", "detail": "EMPTY->MOTION", "ts": 1.0})
            notifier({"energy": 0.5})  # snapshots must be ignored
            deadline = time.time() + 5
            while time.time() < deadline and not received:
                time.sleep(0.02)
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0]["detail"], "EMPTY->MOTION")
        finally:
            if notifier:
                notifier.close()
            srv.shutdown()
            srv.server_close()

    def test_rejects_non_http_urls(self):
        notifier = WebhookNotifier(["file:///etc/passwd", "ftp://x"])
        self.assertEqual(notifier.urls, [])
        notifier.close()


class EngineUpgradeTests(unittest.TestCase):
    def test_idle_ticks_refresh_calibration_countdown(self):
        class _Silent(CaptureBackend):
            name = "silent"
            description = "silent"

            def available(self):
                return True

            def read(self):
                return None

        eng = SensingEngine(_Silent(), calibrate_seconds=30.0)
        eng._t_start = time.time() - 10.0
        eng._publish_idle(calibrating=True)
        snap = eng.get_snapshot()
        self.assertTrue(snap["calibrating"])
        self.assertGreater(snap["calib_remaining"], 15.0)
        self.assertLessEqual(snap["calib_remaining"], 20.5)

    def test_links_expose_age_stale_and_peak_hz(self):
        eng = SensingEngine(select_backend("simulate"), calibrate_seconds=0.0)
        eng._process(eng.backend.read(), calibrating=False)
        links = eng.get_snapshot()["links"]
        self.assertTrue(links)
        for lk in links:
            self.assertIn("age", lk)
            self.assertIn("stale", lk)
            self.assertIn("peak_hz", lk)
            self.assertFalse(lk["stale"])
        bssid = links[0]["bssid"]
        # An old sample timestamp makes every link look stale on the next tick.
        old = eng.backend.read()
        old.ts -= 200.0
        eng._process(old, calibrating=False)
        aged = next(l for l in eng.get_snapshot()["links"]
                    if l["bssid"] == bssid)
        self.assertGreater(aged["age"], 90.0)
        self.assertTrue(aged["stale"])

    def test_snapshot_is_isolated_from_callers(self):
        eng = SensingEngine(select_backend("simulate"))
        snap = eng.get_snapshot()
        snap["links"].append({"bogus": 1})
        snap["sectors"].append(99.0)
        again = eng.get_snapshot()
        self.assertEqual(again["links"], [])
        self.assertEqual(again["sectors"], [])

    def test_idle_marks_offline_and_a_fresh_sample_clears_it(self):
        class _Silent(CaptureBackend):
            name = "silent"
            description = "silent"

            def available(self):
                return True

            def read(self):
                return None

        eng = SensingEngine(_Silent(), calibrate_seconds=0.0)
        eng._last_sample_at = time.time() - 10.0
        eng._publish_idle(calibrating=False)
        self.assertTrue(eng.get_snapshot()["offline"])

        eng2 = SensingEngine(select_backend("simulate"), calibrate_seconds=0.0)
        eng2._process(eng2.backend.read(), calibrating=False)
        self.assertFalse(eng2.get_snapshot()["offline"])

    def test_backend_failures_are_surfaced_not_fatal(self):
        class _Broken(CaptureBackend):
            name = "broken"
            description = "broken"

            def available(self):
                return True

            def read(self):
                raise RuntimeError("radio gone")

        eng = SensingEngine(_Broken(), interval=0.01, calibrate_seconds=0.0)
        eng.start()
        time.sleep(0.1)
        eng.stop()
        self.assertIn("radio gone", eng.get_snapshot()["error"])


if __name__ == "__main__":
    unittest.main()
