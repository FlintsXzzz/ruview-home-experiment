"""Tests for the sensing math: fusion, anomaly debounce, filter semantics,
localized ping parsing and the macOS scan cache.
"""

from __future__ import annotations

import unittest
from unittest import mock

from wraith.capture import Sample, _FilteredBackend
from wraith.capture.base import CaptureBackend
from wraith.capture.macos import MacOSBackend
from wraith.capture.ping import _ping_once
from wraith.dsp import AnomalyZScore, LinkStats
from wraith.fusion import dominant_sector, fuse_energy, sector_energies


def _stat(bssid, energy, *, last_seen=0.0, reliable=True, samples=20):
    return LinkStats(bssid=bssid, energy=energy, reliable=reliable,
                     samples=samples, last_seen=last_seen)


class FusionTests(unittest.TestCase):
    def test_freshest_strongest_link_drives_room(self):
        now = 1000.0
        links = {"A": _stat("A", 0.2, last_seen=now),
                 "B": _stat("B", 0.9, last_seen=now)}
        fused, n = fuse_energy(links, now=now)
        self.assertAlmostEqual(fused, 0.9)
        self.assertEqual(n, 2)

    def test_stale_links_are_excluded_from_fusion_and_count(self):
        now = 1000.0
        links = {
            "A": _stat("A", 0.9, last_seen=now - 500.0),   # ghost, high energy
            "B": _stat("B", 0.1, last_seen=now),           # real, quiet
        }
        fused, n = fuse_energy(links, now=now)
        self.assertAlmostEqual(fused, 0.1)  # a ghost cannot pin the room high
        self.assertEqual(n, 1)

    def test_all_stale_returns_zero(self):
        now = 1000.0
        fused, n = fuse_energy(
            {"A": _stat("A", 0.9, last_seen=now - 500.0)}, now=now)
        self.assertEqual((fused, n), (0.0, 0))

    def test_sectors_skip_stale_and_keep_three_slots(self):
        now = 1000.0
        order = ["A", "B", "C"]
        links = {
            "A": _stat("A", 0.5, last_seen=now),
            "B": _stat("B", 0.9, last_seen=now - 500.0),
            "C": _stat("C", 0.3, last_seen=now),
        }
        sec = sector_energies(links, order, now=now)
        self.assertEqual(len(sec), 3)
        self.assertAlmostEqual(sec[0], 0.5)
        self.assertAlmostEqual(sec[1], 0.0)  # B was stale
        self.assertAlmostEqual(sec[2], 0.3)
        idx, conf = dominant_sector(sec)
        self.assertEqual(idx, 0)
        self.assertGreater(conf, 0.5)

    def test_warmup_links_still_report_something(self):
        # No link has enough samples to be reliable -> fall back, don't go blind.
        now = 1000.0
        links = {"A": _stat("A", 0.4, last_seen=now, reliable=False, samples=6)}
        fused, n = fuse_energy(links, now=now)
        self.assertAlmostEqual(fused, 0.4)
        self.assertEqual(n, 0)

    def test_scan_cached_links_cannot_drive_room_energy(self):
        now = 1000.0
        cached = _stat("AP", 0.95, last_seen=now)
        cached.cached = True
        links = {"AP": cached, "LIVE": _stat("LIVE", 0.05, last_seen=now)}
        fused, n = fuse_energy(links, now=now)
        self.assertAlmostEqual(fused, 0.05)
        self.assertEqual(n, 2)

    def test_cached_links_are_used_when_they_are_all_there_is(self):
        now = 1000.0
        only = _stat("AP", 0.6, last_seen=now)
        only.cached = True
        self.assertAlmostEqual(fuse_energy({"AP": only}, now=now)[0], 0.6)


class AnomalyTests(unittest.TestCase):
    def test_alternating_spikes_do_not_accumulate(self):
        a = AnomalyZScore(window=40, k=2.0, debounce=3, cooldown=5)
        for _ in range(20):
            a.push(0.0)
        fired = 0
        # H,H,L,H,H used to fire under the old leaky counter.
        for val in (10.0, 10.0, 0.0, 10.0, 10.0):
            _z, is_anom = a.push(val)
            fired += 1 if is_anom else 0
        self.assertEqual(fired, 0)

    def test_sustained_burst_fires_once_then_cools_down(self):
        a = AnomalyZScore(window=40, k=2.0, debounce=3, cooldown=5)
        for _ in range(20):
            a.push(0.05)
        results = [a.push(10.0)[1] for _ in range(8)]
        self.assertEqual(results.count(True), 1)  # fires exactly once
        fired_at = results.index(True)
        self.assertGreaterEqual(fired_at, 2)      # needs consecutive hot samples
        self.assertFalse(any(results[fired_at + 1:]))  # cooldown suppresses the rest


class OnlyConnectedTests(unittest.TestCase):
    class _NoPrimary(CaptureBackend):
        name = "nop"
        description = "no primary"

        def available(self):
            return True

        def read(self):
            return Sample(ts=1.0, links={"A": -50.0}, primary=None)

    def test_primary_none_with_only_connected_reports_nothing(self):
        b = _FilteredBackend(self._NoPrimary(), only_connected=True)
        self.assertIsNone(b.read())

    def test_without_only_connected_links_survive(self):
        b = _FilteredBackend(self._NoPrimary())
        s = b.read()
        self.assertEqual(s.links, {"A": -50.0})

    class _Cached(CaptureBackend):
        name = "cached"
        description = "cached"

        def available(self):
            return True

        def read(self):
            return Sample(ts=1.0, links={"A": -50.0, "B": -60.0},
                          primary="A", cached={"B"})

    def test_cached_flag_survives_filtering(self):
        self.assertEqual(_FilteredBackend(self._Cached()).read().cached, {"B"})
        self.assertEqual(
            _FilteredBackend(self._Cached(), ignore_bssids=["B"]).read().cached,
            set())


class PingParsingTests(unittest.TestCase):
    @staticmethod
    def _rtt(stdout: str):
        fake = mock.Mock(stdout=stdout)
        with mock.patch("wraith.capture.ping.subprocess.run",
                        return_value=fake):
            return _ping_once("192.168.1.1")

    def test_localized_rtt_is_parsed(self):
        self.assertAlmostEqual(
            self._rtt("Respuesta desde 192.168.1.1: tiempo=3 ms"), 3.0)

    def test_less_than_one_ms(self):
        self.assertEqual(self._rtt("Reply from 192.168.1.1: time<1ms"), 1.0)

    def test_unreachable_returns_none(self):
        self.assertIsNone(self._rtt("Destination host unreachable."))


_SP_TEXT = """Wi-Fi:

      Interfaces:
        en0:
          Current Network Information:
            MyNet:
              PHY Mode: 802.11ax
              Signal / Noise: -55 dBm / -92 dBm
          Other Local Wi-Fi Networks:
            Neighbor1:
              Signal / Noise: -70 dBm / -90 dBm
"""


class MacOSScanTests(unittest.TestCase):
    def test_sysprofiler_output_is_cached_and_kept_stable(self):
        b = MacOSBackend()
        b._mode = "sysprofiler"
        with mock.patch("wraith.capture.macos._run",
                        return_value=_SP_TEXT) as run:
            s1 = b.read()
            s2 = b.read()
        self.assertEqual(run.call_count, 1)  # second read served from cache
        self.assertEqual(s1.links["connected"], -55.0)
        self.assertEqual(s1.ssids["connected"], "MyNet")
        self.assertEqual(s2.links["Neighbor1"], -70.0)
        # Neighbours are scan-cached; the connected AP is live.
        self.assertNotIn("connected", s1.cached)
        self.assertIn("Neighbor1", s2.cached)


if __name__ == "__main__":
    unittest.main()
