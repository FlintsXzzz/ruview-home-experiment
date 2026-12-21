"""Tests for integrations/ravenscope/csi_udp.py — the ESP32/CSI backend.

Two import modes on purpose:

* the pure wire/DSP helpers are loaded against a **stub seam**, so they run
  in any checkout, with or without a vendored RavenScope copy;
* the backend/engine tests load the **real** ``ravenscope.capture.base`` and
  ``ravenscope.dsp`` and are skipped when no RavenScope checkout is present
  (``RAVENSCOPE_DIR`` override, else ``.opencode/vendor/raven-scope``).

Nothing here binds a fixed port: backends bind port 0 and the fake node
sends to whatever port the backend reports.
"""

import dataclasses
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import fake_csi_node as fake  # noqa: E402
import scope  # noqa: E402

INTEG = ROOT / "integrations" / "ravenscope"
BACKEND_SRC = INTEG / "csi_udp.py"
VENDOR = Path(
    os.environ.get("RAVENSCOPE_DIR", str(ROOT / ".opencode" / "vendor" / "raven-scope"))
)
CAPTURE_DIR = VENDOR / "ravenscope" / "capture"


def _stub_base():
    """Minimal stand-in for ravenscope.capture.base (pure-helper tests only)."""

    @dataclasses.dataclass
    class Sample:
        ts: float
        links: dict = dataclasses.field(default_factory=dict)
        ssids: dict = dataclasses.field(default_factory=dict)
        primary = None
        unit: str = "dBm"

        @property
        def n(self):
            return len(self.links)

    class CaptureBackend:
        name = "base"
        description = "abstract backend"
        quantity = "rssi"

        def available(self):
            return False

        def read(self):
            raise NotImplementedError

        def close(self):
            pass

    mod = types.ModuleType("base")
    mod.Sample = Sample
    mod.CaptureBackend = CaptureBackend
    return mod


def _load(name, stub=False):
    """Load csi_udp.py under `name`, optionally against the stub seam."""
    inserted = []
    if stub:
        sys.modules["base"] = _stub_base()
    else:
        inserted.append(str(CAPTURE_DIR))
        sys.path.insert(0, str(CAPTURE_DIR))
    try:
        spec = importlib.util.spec_from_file_location(name, BACKEND_SRC)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        for path in inserted:
            sys.path.remove(path)
        if stub:
            sys.modules.pop("base", None)


HAVE_VENDOR = (CAPTURE_DIR / "base.py").is_file()
NEEDS_VENDOR = unittest.skipUnless(
    HAVE_VENDOR, "no RavenScope checkout (set RAVENSCOPE_DIR)"
)


class TestWireFormat(unittest.TestCase):
    """Pure helpers, loaded against the stub seam."""

    @classmethod
    def setUpClass(cls):
        cls.m = _load("csi_udp_pure", stub=True)

    def test_amps_to_db_matches_rssi_scale(self):
        self.assertEqual(self.m.amps_to_db([1.0]), [0.0])
        self.assertAlmostEqual(self.m.amps_to_db([10.0])[0], 20.0)
        self.assertAlmostEqual(self.m.amps_to_db([100.0])[0], 40.0)
        # 0 and sub-unity amplitudes clamp to 1.0 instead of -inf
        self.assertEqual(self.m.amps_to_db([0.0, 0.5]), [0.0, 0.0])

    def test_amps_to_db_keeps_raw_amplitude_out_of_dsp_range(self):
        """A 38-unit amplitude is ~31.6 dB, not 38 — the whole point."""
        value = self.m.amps_to_db([38.0])[0]
        self.assertGreater(value, 30.0)
        self.assertLess(value, 33.0)

    def test_encode_decode_round_trip(self):
        amps = [float(v) for v in range(20, 84)]
        data = fake.encode_frame(3, amps, seq=11, rng=fake.random.Random(1))
        self.assertEqual(len(data), 20 + 2 * len(amps))
        frame = self.m.parse_frame(data)
        self.assertIsNotNone(frame)
        self.assertEqual(frame["node_id"], 3)
        self.assertEqual(frame["n_subcarriers"], 64)
        self.assertEqual(frame["n_antennas"], 1)
        self.assertEqual(frame["seq"], 11)
        self.assertEqual(frame["rssi"], -45)
        self.assertEqual(len(frame["amplitudes"]), 64)
        for want, got in zip(amps, frame["amplitudes"]):
            self.assertAlmostEqual(want, got, delta=4.0)  # Q is nonzero noise

    def test_rejects_non_adr018_datagrams(self):
        good = fake.encode_frame(1, [30.0] * 64, seq=1, rng=fake.random.Random(2))
        cases = {
            "empty": b"",
            "short": b"\x01\x02\x03",
            "wrong magic": b"\xde\xad\xbe\xef" + good[4:],
            "truncated payload": good[:20] + good[20:60],
            "zero antennas": good[:5] + b"\x00" + good[6:],
            "zero subcarriers": good[:6] + b"\x00\x00" + good[8:],
        }
        for label, data in cases.items():
            with self.subTest(label):
                self.assertIsNone(self.m.parse_frame(data))

    def test_vitals_packet_is_recognized_but_not_decoded(self):
        vitals = fake.struct.pack("<I", 0xC5110002) + b"\x00" * 28
        self.assertTrue(self.m.is_vitals(vitals))
        self.assertIsNone(self.m.parse_frame(vitals))

    def test_links_node_granularity_is_one_link_per_node(self):
        frame = self.m.parse_frame(fake.encode_frame(4, [40.0] * 64, seq=1))
        links = self.m.links_for(frame, "node")
        self.assertEqual(list(links), ["node4"])
        self.assertAlmostEqual(
            links["node4"], sum(self.m.amps_to_db(frame["amplitudes"])) / 64
        )

    def test_links_subcarrier_granularity_is_one_link_per_subcarrier(self):
        frame = self.m.parse_frame(fake.encode_frame(2, [40.0] * 64, seq=1))
        links = self.m.links_for(frame, "subcarrier")
        self.assertEqual(len(links), 64)
        self.assertIn("n2:sc0", links)
        self.assertIn("n2:sc63", links)


class TestFakeNode(unittest.TestCase):
    """The demo emitter has to be a valid ADR-018 talker, not just pretty."""

    def test_synthesize_stays_in_signed_byte_range(self):
        rng = fake.random.Random(5)
        for scenario in ("empty", "walk"):
            for t in (0.0, 3.7, 21.4):
                for k in (0, 31, 63):
                    amp = fake.synthesize(k, t, scenario, rng)
                    self.assertGreaterEqual(amp, 1.0)
                    self.assertLessEqual(amp, 127.0)

    def test_walk_modulates_common_mode_but_empty_does_not(self):
        """Walk must move the mean (the DSP sees means), empty must not."""
        rng = fake.random.Random(9)
        empty = [fake.synthesize(10, t / 10.0, "empty", rng) for t in range(1, 40)]
        walk = [fake.synthesize(10, t / 10.0, "walk", rng) for t in range(1, 40)]
        self.assertLess(_spread(empty), 2.0)   # receiver noise only
        self.assertGreater(_spread(walk), 5.0)  # common-mode modulation

    def test_scenario_cycle_splits_at_twenty_seconds(self):
        self.assertEqual(fake.scenario_at(0.0), "empty")
        self.assertEqual(fake.scenario_at(19.9), "empty")
        self.assertEqual(fake.scenario_at(20.0), "walk")
        self.assertEqual(fake.scenario_at(31.9), "walk")
        self.assertEqual(fake.scenario_at(32.0), "empty")

    def test_rejects_impossible_node_ids(self):
        self.assertEqual(fake.main(["--node-id", "0", "--seconds", "0.1"]), 2)
        self.assertEqual(fake.main(["--node-id", "250", "--nodes", "9"]), 2)
        self.assertEqual(fake.main(["--hz", "0"]), 2)


def _spread(values):
    return max(values) - min(values)


def _sink():
    """A bound UDP socket standing in for the receiver (never reads)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0))
    return sock, sock.getsockname()[1]


@NEEDS_VENDOR
class TestBackendLive(unittest.TestCase):
    """Backend against a real UDP source and the real RavenScope seam."""

    @classmethod
    def setUpClass(cls):
        cls.m = _load("csi_udp_live")

    def _backend(self, **kw):
        backend = self.m.CsiUdpBackend(bind="127.0.0.1", port=0, **kw)
        return backend, backend.port

    def _send(self, port, node_id=1, amps=None, seq=1):
        amps = amps if amps is not None else [40.0] * 64
        data = fake.encode_frame(node_id, amps, seq=seq, rng=fake.random.Random(seq))
        target = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            target.sendto(data, ("127.0.0.1", port))
        finally:
            target.close()

    def test_read_returns_db_sample_and_no_sectors(self):
        backend, port = self._backend()
        try:
            self.assertIsNone(backend.read())  # nothing sent yet
            self._send(port, node_id=1)
            time.sleep(0.02)
            sample = backend.read()
            self.assertIsNotNone(sample)
            self.assertEqual(sample.unit, "dB")
            self.assertEqual(list(sample.links), ["node1"])
            self.assertFalse(backend.sectors)
            self.assertEqual(backend.quantity, "csi")
            self.assertAlmostEqual(sample.links["node1"], 32.04, delta=2.0)
            self.assertEqual(sample.ssids["node1"], "ESP32 node 1")
        finally:
            backend.close()

    def test_subcarrier_granularity_expands_links(self):
        backend, port = self._backend(granularity="subcarrier")
        try:
            self._send(port, node_id=2)
            time.sleep(0.02)
            sample = backend.read()
            self.assertEqual(len(sample.links), 64)
            self.assertIn("n2:sc0", sample.links)
        finally:
            backend.close()

    def test_junk_and_vitals_packets_do_not_break_the_stream(self):
        backend, port = self._backend()
        try:
            junk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            junk.sendto(b"not a frame", ("127.0.0.1", port))
            junk.sendto(b"\x02\x00\x11\xc5" + b"\x00" * 28, ("127.0.0.1", port))
            junk.close()
            self._send(port, node_id=1)
            time.sleep(0.02)
            self.assertIsNotNone(backend.read())
            stats = backend.stats()
            self.assertGreaterEqual(stats["dropped"], 1)
            self.assertEqual(stats["vitals"], 1)
            self.assertEqual(stats["nodes"], [1])
        finally:
            backend.close()

    def test_silent_node_expires(self):
        backend, port = self._backend(stale_seconds=0.05)
        try:
            self._send(port)
            time.sleep(0.02)
            self.assertIsNotNone(backend.read())
            time.sleep(0.08)
            self.assertIsNone(backend.read())
        finally:
            backend.close()

    def test_node_filter_accepts_only_listed_ids(self):
        backend, port = self._backend(nodes=[2])
        try:
            self._send(port, node_id=1)
            time.sleep(0.02)
            self.assertIsNone(backend.read())
            self._send(port, node_id=2)
            time.sleep(0.02)
            sample = backend.read()
            self.assertEqual(list(sample.links), ["node2"])
            self.assertEqual(backend.stats()["ignored"], 1)
        finally:
            backend.close()

    def test_record_tee_is_a_valid_scope_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frames.jsonl"
            backend, port = self._backend(record_path=str(path))
            try:
                for seq in range(3):
                    self._send(port, node_id=1, seq=seq)
                time.sleep(0.05)
                backend.read()
            finally:
                backend.close()
            rows = scope.load_replay(path)
            self.assertEqual(len(rows), 3)
            self.assertEqual(len(rows[0]["amplitudes"]), 64)
            self.assertEqual(rows[0]["node_id"], 1)
            self.assertIsNone(rows[0]["state"])  # CSI alone asserts no presence

    def test_engine_motion_energy_rises_from_empty_to_walk(self):
        """The actual claim: a walk raises the engine's energy, empty does not."""
        ravenscope = _import_ravenscope()
        empty_peak, walk_peak = None, None
        for scenario in ("empty", "walk"):
            backend, port = self._backend()
            sender = threading.Thread(
                target=_stream, args=(port, scenario, 2.6), daemon=True
            )
            engine = ravenscope.SensingEngine(
                backend=backend, store=None, interval=0.2, calibrate_seconds=0.4
            )
            sender.start()
            engine.start()
            peaks = []
            deadline = time.monotonic() + 2.4
            while time.monotonic() < deadline:
                snap = engine.get_snapshot()
                if not snap["calibrating"]:
                    peaks.append(snap["energy"])
                time.sleep(0.1)
            engine.stop()
            backend.close()
            sender.join(timeout=3.0)
            self.assertTrue(peaks, "engine produced no samples")
            if scenario == "empty":
                empty_peak = max(peaks)
            else:
                walk_peak = max(peaks)
        self.assertLess(empty_peak, 0.15)
        self.assertGreater(walk_peak, 0.15)
        self.assertGreater(walk_peak, empty_peak + 0.10)


def _stream(port, scenario, seconds):
    rng = fake.random.Random(3)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = time.monotonic()
    seq = 0
    try:
        while time.monotonic() - start < seconds:
            t = time.monotonic() - start
            amps = [fake.synthesize(k, t, scenario, rng) for k in range(64)]
            sock.sendto(fake.encode_frame(1, amps, seq, rng=rng), ("127.0.0.1", port))
            seq += 1
            time.sleep(0.05)
    finally:
        sock.close()


def _import_ravenscope():
    if str(VENDOR) not in sys.path:
        sys.path.insert(0, str(VENDOR))
    import ravenscope  # noqa: F401
    from ravenscope import engine as rv_engine

    return types.SimpleNamespace(SensingEngine=rv_engine.SensingEngine)


class TestApplyScript(unittest.TestCase):
    """The installer must verify its anchors without touching the tree."""

    def test_check_mode_succeeds_on_a_real_checkout(self):
        if not HAVE_VENDOR:
            self.skipTest("no RavenScope checkout")
        result = subprocess.run(
            [sys.executable, str(INTEG / "apply.py"), str(VENDOR), "--check"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dry run", result.stdout)
        self.assertIn("sector suppression", result.stdout)

    def test_refuses_a_non_ravenscope_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, str(INTEG / "apply.py"), tmp, "--check"],
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a RavenScope checkout", result.stderr)

    def test_backend_source_has_no_repo_imports(self):
        """It has to be droppable into a plain RavenScope checkout."""
        text = BACKEND_SRC.read_text(encoding="utf-8")
        for forbidden in ("csi_receiver", "from scripts", "ruview_home"):
            self.assertNotIn(forbidden, text)
        self.assertIn("from .base import", text)


if __name__ == "__main__":
    unittest.main()
