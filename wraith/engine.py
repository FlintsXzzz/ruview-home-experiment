"""The sensing engine: the loop that turns WiFi readings into room state.

Runs in a background thread. Each tick it:
  1. reads a Sample from the capture backend,
  2. updates per-AP DSP (Hampel -> baseline -> motion energy -> coherence),
  3. fuses links into one room-energy value + coarse sector,
  4. drives the room state machine + anomaly detector,
  5. logs to SQLite and updates an atomic snapshot for the web UI.

The snapshot is replaced atomically under a lock, and every getter returns a
deep-enough copy that a consumer can never mutate engine state.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .calibration import load_calibration, save_calibration
from .capture import CaptureBackend
from .csi import CsiAnalyzer, CsiSource
from .dsp import AnomalyZScore, LinkProcessor
from .fusion import dominant_sector, fuse_energy, sector_energies
from .state import RoomState, StateConfig
from .store import Store

_SECTOR_NAMES = ["left", "center", "right"]
#: A link that has not updated for this long is flagged stale (macOS neighbour
#: scans can be ~60 s apart, so this must be generous).
_STALE_AFTER = 90.0
#: A processor unseen for this long is evicted entirely (MAC randomisation and
#: roaming would otherwise grow the link table forever).
_EVICT_AFTER = 600.0


@dataclass
class Snapshot:
    ts: float = 0.0
    energy: float = 0.0
    z: float = 0.0
    state: str = "EMPTY"
    dwell: float = 0.0
    n_links: int = 0
    n_reliable: int = 0
    calibrating: bool = True
    calib_remaining: float = 0.0
    backend: str = ""
    backend_desc: str = ""
    unit: str = "dBm"
    sector: str = ""
    sector_conf: float = 0.0
    sectors: List[float] = field(default_factory=list)
    links: List[dict] = field(default_factory=list)
    ruview_note: str = ""
    ruview_installed: bool = False
    error: str = ""
    offline: bool = False
    csi: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = self.__dict__.copy()
        d["sectors"] = list(self.sectors)
        d["links"] = [dict(l) for l in self.links]
        return d


class SensingEngine:
    def __init__(self, backend: CaptureBackend, store: Optional[Store] = None,
                 interval: float = 0.4, calibrate_seconds: float = 30.0,
                 state_cfg: Optional[StateConfig] = None,
                 ruview_note: str = "", ruview_installed: bool = False,
                 calibration_load: Optional[str] = None,
                 calibration_save: Optional[str] = None,
                 csi_source: Optional[CsiSource] = None):
        self.backend = backend
        self.store = store
        self.csi_source = csi_source
        self.csi = CsiAnalyzer() if csi_source is not None else None
        self.interval = interval
        self.calibrate_seconds = calibrate_seconds
        self.procs: Dict[str, LinkProcessor] = {}
        self.order: List[str] = []
        self.room = RoomState(state_cfg)
        self.anomaly = AnomalyZScore()
        self.snapshot = Snapshot(backend=backend.name,
                                 backend_desc=backend.description,
                                 ruview_note=ruview_note,
                                 ruview_installed=ruview_installed)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._listeners: List[Callable[[dict], None]] = []
        self._t_start = 0.0
        self._calibrated = False
        self._last_sample_at = 0.0
        self._calib_saved = (load_calibration(calibration_load)
                             if calibration_load else {})
        self._calibration_save = calibration_save

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self._t_start = time.time()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        if self.csi_source is not None:
            try:
                self.csi_source.close()
            except Exception:
                pass
        # Only close the backend once the loop is really done: closing a WLAN
        # handle (or the store) out from under an in-flight read is a
        # use-after-close. A wedged backend is abandoned; the thread is a
        # daemon, so the process can still exit.
        if self._thread is None or not self._thread.is_alive():
            try:
                self.backend.close()
            except Exception:
                pass

    @property
    def uptime(self) -> float:
        return max(0.0, time.time() - self._t_start) if self._t_start else 0.0

    def add_listener(self, fn: Callable[[dict], None]) -> None:
        with self._lock:
            self._listeners.append(fn)

    def remove_listener(self, fn: Callable[[dict], None]) -> None:
        with self._lock:
            if fn in self._listeners:
                self._listeners.remove(fn)

    def get_snapshot(self) -> dict:
        with self._lock:
            return self.snapshot.to_dict()

    # -- main loop ---------------------------------------------------------
    def _run(self) -> None:
        calib_done = False
        while not self._stop.is_set():
            tick = time.time()
            calibrating = tick - self._t_start < self.calibrate_seconds

            self._poll_csi()

            sample = None
            try:
                sample = self.backend.read()
            except Exception as e:
                self._set_error(f"backend: {type(e).__name__}: {e}")
                sample = None
            if self._stop.is_set():
                break  # shut down before touching the store again

            if sample and sample.links:
                try:
                    self._process(sample, calibrating)
                except Exception as e:  # keep the monitor alive, surface it
                    self._set_error(f"{type(e).__name__}: {e}")
            else:
                # No links this tick: still refresh the countdown/state so the
                # UI doesn't freeze during calibration or a radio dropout.
                self._publish_idle(calibrating)

            if not calibrating and not calib_done:
                self._finish_calibration()
                calib_done = True

            # pace the loop
            dt = time.time() - tick
            time.sleep(max(0.0, self.interval - dt))

    def _finish_calibration(self) -> None:
        for p in self.procs.values():
            p.finalize_calibration()
        if self.procs:
            self.room.since = time.time()
        self._calibrated = True
        if self._calibration_save and self.procs:
            save_calibration(
                self._calibration_save,
                {b: {"baseline": p.stats.baseline, "noise_floor": p.noise_floor}
                 for b, p in self.procs.items()})

    def _poll_csi(self) -> None:
        """Drain a bounded batch of CSI rows so a burst can't starve sensing."""
        if self.csi is None or self.csi_source is None:
            return
        for _ in range(8):
            row = self.csi_source.read_one()
            if row is None:
                break
            self.csi.push(row)

    def _csi_dict(self) -> dict:
        return self.csi.snapshot().to_dict() if self.csi is not None else {}

    def _set_error(self, msg: str) -> None:
        with self._lock:
            self.snapshot.error = msg

    def _publish_idle(self, calibrating: bool) -> None:
        now = time.time()
        transition = None
        if not calibrating:
            # Feed a zero-energy tick so the room state decays honestly
            # instead of freezing on the last value when the radio vanishes.
            # empty_hold + debounce already prevent a single dropped read from
            # flipping the room to EMPTY.
            _state, transition = self.room.update(0.0, now=now)
            self.anomaly.push(0.0)
            if transition:
                if self.store:
                    self.store.log_event(now, "transition", transition)
                self._emit_event("transition", transition, now)
        with self._lock:
            s = self.snapshot
            s.ts = now
            s.calibrating = calibrating
            s.calib_remaining = max(
                0.0, self.calibrate_seconds - (now - self._t_start))
            s.state = self.room.state
            s.dwell = round(self.room.dwell, 1)
            s.offline = (not self._last_sample_at
                         or now - self._last_sample_at > 5.0)
            s.csi = self._csi_dict()

    def _process(self, sample, calibrating: bool) -> None:
        now = time.time()
        self._last_sample_at = now
        for bssid, rssi in sample.links.items():
            ssid = sample.ssids.get(bssid, "")
            if bssid not in self.procs:
                saved = self._calib_saved.get(bssid.upper()) or {}
                seed_floor = float(saved.get("noise_floor", 0.0))
                if seed_floor <= 0.0 and self._calibrated and self.procs:
                    # An AP discovered after calibration never saw the quiet
                    # baseline. Seed it from the room's median floor, otherwise
                    # ordinary jitter reads as strong motion.
                    floors = sorted(p.noise_floor for p in self.procs.values())
                    seed_floor = floors[len(floors) // 2]
                self.procs[bssid] = LinkProcessor(
                    bssid, ssid=ssid,
                    fs=1.0 / max(self.interval, 1e-3),
                    baseline=saved.get("baseline"),
                    noise_floor=seed_floor)
                self.order.append(bssid)
            elif ssid and not self.procs[bssid].stats.ssid:
                self.procs[bssid].stats.ssid = ssid
            self.procs[bssid].push(rssi, calibrating)
            self.procs[bssid].stats.last_seen = sample.ts
            self.procs[bssid].stats.cached = bssid in getattr(sample, "cached", ())

        # Evict illuminators that vanished long ago so the link table stays
        # bounded over multi-day runs.
        ghosts = [b for b, p in self.procs.items()
                  if p.stats.last_seen
                  and now - p.stats.last_seen > _EVICT_AFTER]
        for b in ghosts:
            self.procs.pop(b, None)
            try:
                self.order.remove(b)
            except ValueError:
                pass

        link_stats = {b: p.stats for b, p in self.procs.items()}
        fused, n_reliable = fuse_energy(link_stats, now=now)
        sec_e = sector_energies(link_stats, self.order, sectors=3, now=now)
        sec_idx, sec_conf = dominant_sector(sec_e)

        if calibrating:
            z, is_anom = 0.0, False
            state, transition = self.room.state, None
        else:
            z, is_anom = self.anomaly.push(fused)
            state, transition = self.room.update(fused, now=sample.ts)

        # build link view sorted by signal strength
        links_view = []
        for b in self.order:
            st = self.procs[b].stats
            age = max(0.0, now - st.last_seen) if st.last_seen else 0.0
            links_view.append({
                "bssid": b,
                "ssid": st.ssid or "(hidden)",
                "rssi": round(st.last_rssi, 1),
                "energy": round(st.energy, 3),
                "coherence": round(st.coherence, 3),
                "reliable": st.reliable,
                "cached": st.cached,
                "age": round(age, 1),
                "stale": age > _STALE_AFTER,
                "peak_hz": round(st.peak_hz, 2),
            })
        links_view.sort(key=lambda d: d["rssi"], reverse=True)

        snap = Snapshot(
            ts=sample.ts,
            energy=round(fused, 4),
            z=round(z, 2),
            state=state,
            dwell=round(self.room.dwell, 1),
            n_links=len(sample.links),
            n_reliable=n_reliable,
            calibrating=calibrating,
            calib_remaining=max(0.0, self.calibrate_seconds -
                                (time.time() - self._t_start)),
            backend=self.backend.name,
            backend_desc=self.backend.description,
            unit=sample.unit,
            sector=_SECTOR_NAMES[sec_idx] if sec_idx >= 0 else "",
            sector_conf=round(sec_conf, 2),
            sectors=[round(x, 3) for x in sec_e],
            links=links_view,
            ruview_note=self.snapshot.ruview_note,
            ruview_installed=self.snapshot.ruview_installed,
            csi=self._csi_dict(),
        )
        with self._lock:
            self.snapshot = snap
            listeners = list(self._listeners)

        if self.store:
            self.store.log_sample(sample.ts, fused, state, len(sample.links), z)
            if transition:
                self.store.log_event(sample.ts, "transition", transition)
            if is_anom:
                self.store.log_event(
                    sample.ts, "anomaly", f"z={z:.1f} energy={fused:.2f}")

        if transition:
            self._emit_event("transition", transition, sample.ts)
        if is_anom:
            self._emit_event("anomaly", f"z={z:.1f}", sample.ts)

        payload = snap.to_dict()
        for fn in listeners:
            try:
                fn(payload)
            except Exception:
                pass

    def _emit_event(self, kind: str, detail: str, ts: float) -> None:
        ev = {"_event": kind, "detail": detail, "ts": ts}
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(ev)
            except Exception:
                pass
