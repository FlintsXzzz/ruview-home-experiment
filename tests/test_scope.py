"""Tests for scripts/scope.py — synthetic fixtures only, no captured data.

Covers the pure parts (ring buffer, downsampling, state band, HTML
builder, replay loading) plus one guarded loopback server check on
port 0 that shuts down in a finally block. No sockets are bound to a
fixed port here.
"""

import http.client
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import scope

DISCLAIMER = "Signal display — not body tracking. No pose, no identity, no image."


def frame(ts, amps=(1.0, 2.0), **kw):
    row = {"ts": ts, "node_id": kw.pop("node_id", 1), "amplitudes": list(amps)}
    row.update(kw)
    return scope.normalize_row(row)


def synthetic_frames(n=10):
    return [frame(1000.0 + i * 0.1, amps=(float(i), float(i + 1))) for i in range(n)]


class TestRingBuffer(unittest.TestCase):
    def test_bounded_size_and_order_preserved(self):
        buf = scope.RingBuffer(capacity=3)
        frames = synthetic_frames(5)
        for f in frames:
            buf.append(f)
        self.assertEqual(len(buf), 3)
        self.assertEqual(buf.snapshot(), frames[2:])

    def test_rejects_nonpositive_capacity(self):
        with self.assertRaises(ValueError):
            scope.RingBuffer(capacity=0)


class TestDownsample(unittest.TestCase):
    def test_preserves_first_last_and_monotonic_ts(self):
        frames = synthetic_frames(101)
        out = scope.downsample(frames, 11)
        self.assertEqual(len(out), 11)
        self.assertEqual(out[0], frames[0])
        self.assertEqual(out[-1], frames[-1])
        ts = [f["ts"] for f in out]
        self.assertEqual(ts, sorted(ts))

    def test_noop_when_at_or_below_limit(self):
        frames = synthetic_frames(4)
        self.assertEqual(scope.downsample(frames, 10), frames)


class TestStateBand(unittest.TestCase):
    def test_collapses_consecutive_equal_states(self):
        frames = [
            frame(1.0, state="absent"),
            frame(2.0, state="off"),
            frame(3.0),  # no state: skipped, does not break labelling below
            frame(4.0, presence=True),
            frame(5.0, state="present"),
            frame(6.0, state="absent"),
        ]
        band = scope.build_state_band(frames)
        self.assertEqual([b["label"] for b in band], ["OFF", "ON", "OFF"])
        self.assertEqual(band[0]["count"], 2)
        self.assertEqual((band[0]["start_ts"], band[0]["end_ts"]), (1.0, 2.0))
        self.assertEqual(band[1]["count"], 2)
        self.assertEqual(band[2]["count"], 1)

    def test_empty_when_no_state(self):
        self.assertEqual(scope.build_state_band(synthetic_frames(3)), [])


class TestLoadReplay(unittest.TestCase):
    def test_shape_with_optional_fields(self):
        rows = [
            {
                "ts": 1000.0,
                "node_id": 2,
                "amplitudes": [1.0, 2.0],
                "rssi": -51,
                "phases": [0.1, -0.2],
                "state": "present",
            },
            {"ts": 1000.1, "node_id": 2, "amplitudes": [1.5, 2.5]},
        ]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "frames.jsonl"
            p.write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
            )
            loaded = scope.load_replay(p)
        self.assertEqual(loaded[0]["node_id"], 2)
        self.assertEqual(loaded[0]["rssi"], -51.0)
        self.assertEqual(loaded[0]["phases"], [0.1, -0.2])
        self.assertEqual(loaded[0]["state"], "ON")
        self.assertIsNone(loaded[1]["state"])
        self.assertIsNone(loaded[1]["phases"])

    def test_malformed_row_reports_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.jsonl"
            p.write_text(
                '{"ts": 1.0, "amplitudes": [1.0]}\nnot json\n', encoding="utf-8"
            )
            with self.assertRaises(ValueError) as cm:
                scope.load_replay(p)
        self.assertIn("line 2", str(cm.exception))


class TestBuildHtml(unittest.TestCase):
    def setUp(self):
        self.html = scope.build_html(synthetic_frames(5))

    def test_exact_disclaimer_present_prominently(self):
        self.assertIn(DISCLAIMER, self.html)
        # Title prefix and header banner, i.e. above the traces in the page.
        self.assertIn(f"<title>{DISCLAIMER}", self.html)
        self.assertLess(self.html.index(DISCLAIMER), self.html.index("<canvas"))

    def test_no_external_references(self):
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        self.assertNotIn("cdn", self.html.lower())

    def test_disclaimer_in_module_docstring(self):
        self.assertIn(DISCLAIMER, scope.__doc__)


class TestPlayOnce(unittest.TestCase):
    def test_play_once_leaves_final_frame(self):
        buf = scope.RingBuffer(capacity=10)
        frames = synthetic_frames(4)
        scope.play_replay(
            frames, buf, threading.Event(), loop=False, sleep=lambda _s: None
        )
        self.assertEqual(buf.snapshot(), frames)


class TestMainGuards(unittest.TestCase):
    def test_help_exits_zero(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as cm:
            scope.main(["--help"])
        self.assertEqual(cm.exception.code, 0)
        self.assertIn("--replay", out.getvalue())

    def test_nonloopback_bind_refused_without_flag(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "frames.jsonl"
            p.write_text(
                json.dumps({"ts": 1.0, "node_id": 1, "amplitudes": [1.0]}) + "\n",
                encoding="utf-8",
            )
            err = io.StringIO()
            with redirect_stderr(err):
                rc = scope.main(
                    ["--replay", str(p), "--bind", "0.0.0.0", "--port", "0"]
                )
        self.assertEqual(rc, 2)
        self.assertIn("non-loopback", err.getvalue())


class TestServerGuarded(unittest.TestCase):
    def test_serves_page_and_data_on_port_zero_then_shuts_down(self):
        buf = scope.RingBuffer(capacity=10)
        buf.extend(synthetic_frames(3))
        server = scope.make_server("127.0.0.1", 0, buf)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/")
            resp = conn.getresponse()
            body = resp.read().decode("utf-8")
            conn.close()
            self.assertEqual(resp.status, 200)
            self.assertIn(DISCLAIMER, body)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/data.json")
            resp = conn.getresponse()
            payload = json.loads(resp.read().decode("utf-8"))
            conn.close()
            self.assertEqual(resp.status, 200)
            self.assertEqual(payload["stats"]["count"], 3)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())


class TestFollow(unittest.TestCase):
    """--follow tails a growing JSONL; it must not replay history or die on junk."""

    def test_follow_streams_new_rows_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "live.jsonl"
            p.write_text(
                json.dumps({"ts": 1.0, "node_id": 1, "amplitudes": [1.0]}) + "\n",
                encoding="utf-8",
            )
            buf = scope.RingBuffer(capacity=50)
            stop = threading.Event()
            thread = threading.Thread(
                target=scope.follow_jsonl, args=(p, buf, stop), daemon=True
            )
            thread.start()
            try:
                # the pre-existing row is history, not a live frame
                time.sleep(0.3)
                self.assertEqual(buf.snapshot(), [])
                with p.open("a", encoding="utf-8") as fh:
                    fh.write(
                        json.dumps({"ts": 2.0, "node_id": 1, "amplitudes": [2.0]})
                        + "\n"
                    )
                    fh.flush()
                    self.assertTrue(_wait_for(lambda: len(buf.snapshot()) == 1))
                with p.open("a", encoding="utf-8") as fh:
                    # a partial line must not be parsed until its newline lands
                    fh.write('{"ts": 3.0, "node_id": 1, "amp')
                    fh.flush()
                    time.sleep(0.3)
                    self.assertEqual(len(buf.snapshot()), 1)
                    fh.write('litudes": [3.0]}\n')
                    fh.flush()
                    self.assertTrue(_wait_for(lambda: len(buf.snapshot()) == 2))
                with p.open("a", encoding="utf-8") as fh:
                    fh.write("not json\n")
                    fh.write(
                        json.dumps({"ts": 4.0, "node_id": 1, "amplitudes": [4.0]})
                        + "\n"
                    )
                    fh.flush()
                    self.assertTrue(_wait_for(lambda: len(buf.snapshot()) == 3))
            finally:
                stop.set()
                thread.join(timeout=2.0)
            self.assertEqual([f["ts"] for f in buf.snapshot()], [2.0, 3.0, 4.0])

    def test_follow_waits_for_a_file_that_does_not_exist_yet(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "later.jsonl"
            buf = scope.RingBuffer(capacity=10)
            stop = threading.Event()
            thread = threading.Thread(
                target=scope.follow_jsonl, args=(p, buf, stop), daemon=True
            )
            thread.start()
            try:
                time.sleep(0.3)
                p.write_text(
                    json.dumps({"ts": 9.0, "node_id": 2, "amplitudes": [5.0]}) + "\n",
                    encoding="utf-8",
                )
                self.assertTrue(_wait_for(lambda: len(buf.snapshot()) >= 1))
            finally:
                stop.set()
                thread.join(timeout=2.0)

    def test_loop_is_replay_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "live.jsonl"
            p.write_text("", encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                rc = scope.main(["--follow", str(p), "--loop", "--port", "0"])
        self.assertEqual(rc, 2)
        self.assertIn("--loop applies to --replay only", err.getvalue())

    def test_main_requires_a_source(self):
        with self.assertRaises(SystemExit) as cm:
            with redirect_stderr(io.StringIO()):
                scope.main(["--port", "0"])
        self.assertEqual(cm.exception.code, 2)


def _wait_for(predicate, timeout=3.0, step=0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(step)
    return False


if __name__ == "__main__":
    unittest.main()
