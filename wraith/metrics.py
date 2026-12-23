"""Prometheus text exposition (zero dependencies).

Exposes the live sensing snapshot and the SQLite log's shape as standard
Prometheus metrics, so Wraith can be scraped by Prometheus, Grafana
Agent, VictoriaMetrics or any OpenMetrics-compatible collector. Pure
functions, so the endpoint is fully unit-testable without a server.
"""

from __future__ import annotations

from typing import Iterable, List, Optional

_STATES = ("EMPTY", "STILL", "MOTION", "ACTIVE")
_SECTORS = ("left", "center", "right")


def _esc(value) -> str:
    return (str(value).replace("\\", "\\\\")
            .replace("\n", "\\n").replace('"', '\\"'))


def _labels(**kw) -> str:
    if not kw:
        return ""
    return "{" + ",".join(f'{k}="{_esc(v)}"' for k, v in kw.items()) + "}"


def _family(lines: List[str], name: str, mtype: str, help_: str,
            samples: Iterable[str] = ()) -> None:
    lines.append(f"# HELP {name} {help_}")
    lines.append(f"# TYPE {name} {mtype}")
    lines.extend(samples)


def render(snapshot: Optional[dict] = None, store_stats: Optional[dict] = None,
           uptime: float = 0.0, version: str = "") -> str:
    s = snapshot or {}
    lines: List[str] = []

    def gauge(name: str, help_: str, value) -> None:
        _family(lines, name, "gauge", help_, [f"{name} {value}"])

    gauge("wraith_motion_energy",
          "Fused room motion energy (0..1).",
          f"{float(s.get('energy') or 0.0):.6f}")
    gauge("wraith_anomaly_zscore",
          "Robust z-score of the fused motion energy.",
          f"{float(s.get('z') or 0.0):.4f}")
    gauge("wraith_links", "Visible access points / illuminators.",
          int(s.get("n_links") or 0))
    gauge("wraith_reliable_links", "Links passing the coherence gate.",
          int(s.get("n_reliable") or 0))
    gauge("wraith_calibrating", "1 while learning the quiet baseline.",
          1 if s.get("calibrating") else 0)
    gauge("wraith_calibration_remaining_seconds",
          "Seconds left in calibration.",
          f"{float(s.get('calib_remaining') or 0.0):.1f}")
    gauge("wraith_dwell_seconds", "Seconds in the current room state.",
          f"{float(s.get('dwell') or 0.0):.1f}")
    gauge("wraith_uptime_seconds", "Seconds since the engine started.",
          f"{max(0.0, float(uptime)):.1f}")

    state = str(s.get("state") or "EMPTY")
    _family(lines, "wraith_state", "gauge",
            "Current room state, one-hot.",
            [f'wraith_state{_labels(state=st)} {1 if st == state else 0}'
             for st in _STATES])

    sectors = list(s.get("sectors") or [])
    _family(lines, "wraith_sector_energy", "gauge",
            "Per-sector motion energy (left/center/right).",
            [f'wraith_sector_energy{_labels(sector=nm)} '
             f"{float(sectors[i]) if i < len(sectors) else 0.0:.4f}"
             for i, nm in enumerate(_SECTORS)])

    links = s.get("links") or []

    def link_family(name: str, help_: str, fn) -> None:
        samples = []
        for lk in links:
            labels = _labels(bssid=lk.get("bssid", ""), ssid=lk.get("ssid", ""))
            val = fn(lk)
            if val is None:
                continue
            samples.append(f"{name}{labels} {val}")
        _family(lines, name, "gauge", help_, samples)

    link_family("wraith_link_rssi", "Per-link RSSI in dBm (or pseudo-dBm).",
                lambda lk: f"{float(lk.get('rssi') or 0.0):.1f}")
    link_family("wraith_link_energy", "Per-link motion energy.",
                lambda lk: f"{float(lk.get('energy') or 0.0):.4f}")
    link_family("wraith_link_coherence", "Per-link coherence (trust).",
                lambda lk: f"{float(lk.get('coherence') or 0.0):.4f}")
    link_family("wraith_link_reliable", "1 when the link passes the gate.",
                lambda lk: 1 if lk.get("reliable") else 0)
    link_family("wraith_link_age_seconds", "Seconds since the link updated.",
                lambda lk: (f"{float(lk.get('age') or 0.0):.1f}"
                            if lk.get("age") is not None else None))

    info_labels = _labels(backend=s.get("backend", ""),
                          unit=s.get("unit", ""), version=version)
    _family(lines, "wraith_info", "gauge",
            "Build and capture backend information.",
            [f"wraith_info{info_labels} 1"])

    csi = s.get("csi") or {}
    if csi.get("active"):
        gauge("wraith_csi_motion",
              "CSI-derived motion (coefficient of variation).",
              f"{float(csi.get('motion') or 0.0):.4f}")
        gauge("wraith_csi_breathing_bpm",
              "Breathing-band estimate in breaths/min (heuristic).",
              f"{float(csi.get('breathing_bpm') or 0.0):.1f}")
        gauge("wraith_csi_breathing_confidence",
              "Confidence of the breathing estimate (0..1).",
              f"{float(csi.get('breathing_conf') or 0.0):.3f}")
        gauge("wraith_csi_subcarriers", "Subcarriers in the CSI stream.",
              int(csi.get("subcarriers") or 0))
        gauge("wraith_csi_sample_rate_hz", "Estimated CSI sample rate.",
              f"{float(csi.get('fs') or 0.0):.2f}")
        gauge("wraith_csi_doppler_hz",
              "Dominant motion-band frequency (relative cue).",
              f"{float(csi.get('doppler_hz') or 0.0):.2f}")
        gauge("wraith_csi_synthetic",
              "1 when the CSI is simulated, never real sensing.",
              1 if csi.get("synthetic") else 0)

    if store_stats:
        gauge("wraith_stored_samples",
              "Samples currently persisted in the SQLite log.",
              int(store_stats.get("samples") or 0))
        gauge("wraith_stored_events",
              "Events currently persisted in the SQLite log.",
              int(store_stats.get("events") or 0))
        gauge("wraith_db_bytes", "Size of the SQLite log on disk.",
              int(store_stats.get("db_bytes") or 0))
    return "\n".join(lines) + "\n"
