"""Deterministic fuzz/property tests: parsers must fail closed, never crash.

Every case is seeded, so a failure is reproducible from the seed alone.
"""

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import datasets  # noqa: E402
from wraith.capture.record import ReplayBackend  # noqa: E402
from wraith.csi import (  # noqa: E402
    hampel_series,
    parse_row,
    sanitize_phase,
    variance_ratio_select,
)
from wraith.metrics import render  # noqa: E402
from wraith.state import ACTIVE, EMPTY, MOTION, STILL, RoomState  # noqa: E402

RNG = random.Random(1234)
STATES = {EMPTY, STILL, MOTION, ACTIVE}


def _junk(depth=0):
    choices = [None, True, False, 0, -1, 1e9, "", "x", "1 2 3", [], [1, 2],
               {}, {"a": 1}, float("nan"), float("inf")]
    if depth < 2:
        choices += [[_junk(depth + 1)], {"k": _junk(depth + 1)}]
    return RNG.choice(choices)


class ParserFuzzTests(unittest.TestCase):
    def test_parse_row_never_raises_and_keeps_invariants(self):
        for _ in range(500):
            out = parse_row(_junk())
            if out is not None:
                self.assertGreaterEqual(len(out["amplitudes"]), 2)
                self.assertTrue(all(isinstance(a, float)
                                    for a in out["amplitudes"]))
                if out["phases"] is not None:
                    self.assertEqual(len(out["phases"]),
                                     len(out["amplitudes"]))

    def test_parse_list_never_raises(self):
        for _ in range(500):
            out = datasets._parse_list(_junk())
            self.assertIsInstance(out, list)
            self.assertTrue(all(isinstance(v, float) for v in out))

    def test_mat_and_npy_reject_garbage_with_value_error(self):
        with tempfile.TemporaryDirectory() as td:
            for magic, reader in ((b"\x93NUMPY", datasets.read_npy),
                                  (b"MATLAB 5.0", datasets.read_mat)):
                for i in range(60):
                    p = Path(td) / f"f{i}.bin"
                    p.write_bytes(magic + RNG.randbytes(RNG.randrange(0, 220)))
                    with self.assertRaises(ValueError):
                        reader(p)

    def test_replay_load_survives_garbage(self):
        lines = []
        for _ in range(100):
            j = _junk()
            lines.append(j if isinstance(j, str) else json.dumps(j))
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "g.jsonl"
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertEqual(ReplayBackend._load(str(p)), [])


class DspFuzzTests(unittest.TestCase):
    def test_series_helpers_preserve_length(self):
        for _ in range(100):
            vals = [RNG.uniform(-100, 100)
                    for _ in range(RNG.randrange(0, 80))]
            self.assertEqual(len(hampel_series(vals)), len(vals))
            self.assertEqual(len(sanitize_phase(vals)), len(vals))
            out = variance_ratio_select([vals, vals[::-1]] if vals else [], k=3)
            self.assertIsInstance(out, list)

    def test_room_state_stays_in_enum(self):
        room = RoomState()
        t = 1000.0
        for _ in range(200):
            t += RNG.choice([-5.0, 0.0, 0.4, 10.0])
            energy = RNG.choice([0.0, 0.05, 0.2, 0.4, 0.7, 1.0, -1.0, 5.0])
            state, transition = room.update(energy, now=t)
            self.assertIn(state, STATES)
            if transition is not None:
                self.assertIsInstance(transition, str)
                self.assertIn("->", transition)

    def test_metrics_render_survives_odd_snapshots(self):
        for _ in range(80):
            snap = {
                "energy": RNG.choice([0.5, "0.5", None, "bad"]),
                "state": RNG.choice(["MOTION", None, 7]),
                "sectors": RNG.choice([[1, 2, 3], [], None, ["x"], "nope"]),
                "links": RNG.choice([
                    [{"rssi": -50, "bssid": "a", "ssid": 'q"x\\y'}],
                    [], None, [None, {"rssi": "bad", "age": "old"}]]),
                "csi": RNG.choice([{}, {"active": True, "subcarriers": "x"},
                                   None, {"active": True, "breathing_bpm": "bad"}]),
            }
            text = render(snap, {"samples": RNG.choice([1, None, "x"]),
                                 "events": 0, "db_bytes": 1}, uptime=1.0)
            self.assertIsInstance(text, str)
            self.assertNotIn("\x00", text)


if __name__ == "__main__":
    unittest.main()
