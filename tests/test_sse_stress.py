"""Stress: several SSE clients connect, read, disconnect; the server stays up."""

import json
import threading
import time
import unittest
import urllib.request

from wraith.capture import select_backend
from wraith.engine import SensingEngine
from wraith.server import make_server


class SseStressTests(unittest.TestCase):
    def test_many_stream_clients_clean_up(self):
        engine = SensingEngine(select_backend("simulate"), interval=0.02,
                               calibrate_seconds=0.0)
        engine.start()
        httpd = make_server(engine, None, port=0)
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        errors, done = [], []

        def client(_i):
            try:
                with urllib.request.urlopen(base + "/api/stream",
                                            timeout=10) as resp:
                    got = 0
                    while got < 3:
                        line = resp.readline()
                        if not line:
                            break
                        if line.startswith(b"event:"):
                            got += 1
                done.append(got)
            except Exception as exc:  # noqa: BLE001 - collected for the assert
                errors.append(repr(exc))

        threads = [threading.Thread(target=client, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)
        try:
            with urllib.request.urlopen(base + "/api/state", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                json.loads(resp.read())
            # Every stream listener must be gone once the clients disconnect.
            deadline = time.time() + 10
            while time.time() < deadline and engine._listeners:
                time.sleep(0.05)
            self.assertEqual(engine._listeners, [])
        finally:
            httpd.stop_event.set()
            httpd.shutdown()
            httpd.server_close()
            engine.stop()
        self.assertEqual(errors, [])
        self.assertEqual(len(done), 6)


if __name__ == "__main__":
    unittest.main()
