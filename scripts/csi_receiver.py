#!/usr/bin/env python3
"""DIY ESP32 CSI receiver: ADR-018 UDP frames -> presence/motion events.

Listens for RuView-firmware ADR-018 binary frames (magic 0xC5110001,
20-byte header, signed-byte I/Q pairs) on UDP/5005 and emits evaluate_g2 -
compatible JSONL events {"ts": <epoch>, "state": "present"|"absent",
"node_id": <int>} on a laptop/Pi aggregator. No hardware is required to
*test this code* (tests use synthetic frames), but real events require a
fl flashed ESP32 node — see docs/diy-build.md.

Presence heuristic (per node): mean absolute per-subcarrier amplitude
delta between consecutive frames. The first --calibration-secs learn an
ambient baseline (mean + k*std threshold); afterwards a frame is
"present" when its metric exceeds the threshold. This mirrors the
upstream Tier-2 heuristic class — experimental, false-positive prone
(fans, microwaves). It is NOT a validated presence classifier.

Usage:
  python3 scripts/csi_receiver.py [--bind 0.0.0.0] [--port 5005]
      [--calibration-secs 60] [--out events.jsonl]
"""

import argparse
import json
import ipaddress
import math
import socket
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

MAGIC_LE = struct.pack("<I", 0xC5110001)  # ESP32 is little-endian; BE frames rejected
HEADER_SIZE = 20  # magic(4) + node,ant,nsub,freq,seq,rssi,noise,ppdu,flags(16)


def parse_frame(data: bytes) -> dict | None:
    """Parse one ADR-018 CSI frame. Returns dict or None (bad/truncated)."""
    if len(data) < HEADER_SIZE:
        return None
    if data[:4] != MAGIC_LE:
        return None
    (node_id, n_ant, n_sub, freq, seq, rssi, noise, _ppdu, _flags) = struct.unpack(
        "<BBHIIbbBB", data[4:HEADER_SIZE]
    )
    if n_ant == 0 or n_sub == 0:
        return None
    expected = n_ant * n_sub * 2
    payload = data[HEADER_SIZE : HEADER_SIZE + expected]
    if len(payload) < expected:
        return None
    iq = struct.unpack(f"<{expected}b", payload)  # signed-byte I/Q pairs
    amplitudes = []
    for s in range(n_sub):
        vals = []
        for a in range(n_ant):
            base = (a * n_sub + s) * 2
            vals.append(math.hypot(iq[base], iq[base + 1]))
        amplitudes.append(sum(vals) / len(vals))
    return {
        "node_id": node_id,
        "n_antennas": n_ant,
        "n_subcarriers": n_sub,
        "freq_mhz": freq,
        "seq": seq,
        "rssi": rssi,
        "noise_floor": noise,
        "amplitudes": amplitudes,
    }


VITALS_MAGIC_LE = struct.pack("<I", 0xC5110002)  # little-endian only (see parse_frame)
VITALS_FMT = "<IBBHIbBHffII"  # 32 bytes, see upstream spec in tests


def parse_vitals_packet(data: bytes) -> dict | None:
    """Parse one 32-byte Tier-2 vitals packet (magic 0xC5110002).

    Returns dict with presence/fall/motion flags, breathing/heart-rate
    (node-estimated, experimental), persons, motion energy and score —
    or None for bad magic / truncated input. Values are the node's own
    edge heuristics, NOT validated measurements.
    """
    if len(data) < 32 or data[:4] != VITALS_MAGIC_LE:
        return None
    (
        magic,
        node_id,
        flags,
        breath_x100,
        hr_x10000,
        rssi,
        persons,
        _reserved1,
        motion_energy,
        presence_score,
        ts_ms,
        _reserved2,
    ) = struct.unpack(VITALS_FMT, data[:32])
    return {
        "node_id": node_id,
        "presence": bool(flags & 0x01),
        "fall": bool(flags & 0x02),
        "motion": bool(flags & 0x04),
        "breathing_bpm": breath_x100 / 100.0,
        "heart_rate_bpm": hr_x10000 / 10000.0,
        "rssi": rssi,
        "persons": persons,
        "motion_energy": motion_energy,
        "presence_score": presence_score,
        "timestamp_ms": ts_ms,
    }


class PresenceHeuristic:
    """Adaptive amplitude-delta presence detector for one node."""

    def __init__(self, calibration_secs=60.0, k=3.0):
        self.calibration_secs = float(calibration_secs)
        self.k = float(k)
        self._prev = None
        self._prev_seq = None
        self._cal_start = None
        self._metrics = []
        self._calibrated = False
        self._threshold = None
        self._state = None
        self.calibration_info = None

    def _finalize_calibration(self):
        vals = self._metrics or [0.0]
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / len(vals)
        std = math.sqrt(var)
        # std==0 (perfectly still room): any increase over baseline counts.
        self._threshold = mean + self.k * std
        self._calibrated = True
        self.calibration_info = {
            "n_samples": len(vals),
            "mean": round(mean, 6),
            "std": round(std, 6),
            "threshold": round(self._threshold, 6),
            "k": self.k,
        }

    MIN_CALIBRATION_SAMPLES = 5

    def feed(self, amplitudes, ts, seq=None):
        """Feed one frame's amplitudes. Returns an event dict on state
        change (or first post-calibration determination), else None.
        Empty, length-changing, or seq-discontinuous frames are skipped
        (no determination) — a reboot/loss gap must not become motion."""
        if not amplitudes:
            return None
        if seq is not None and self._prev_seq is not None:
            expected = (self._prev_seq + 1) & 0xFFFFFFFF
            if seq != expected:
                self._prev = list(amplitudes)
                self._prev_seq = seq
                return None
        if seq is not None:
            self._prev_seq = seq
        if self._prev is not None and len(amplitudes) != len(self._prev):
            self._prev = list(amplitudes)
            return None
        had_prev = self._prev is not None
        metric = (
            sum(abs(a - p) for a, p in zip(amplitudes, self._prev)) / len(amplitudes)
            if had_prev
            else 0.0
        )
        self._prev = list(amplitudes)

        if not self._calibrated:
            if self._cal_start is None:
                self._cal_start = ts
            # Finalize BEFORE sampling the current frame (else a motion
            # spike poisons its own baseline); keep collecting past the
            # time window until the minimum sample count is met.
            if (
                ts - self._cal_start >= self.calibration_secs
                and len(self._metrics) >= self.MIN_CALIBRATION_SAMPLES
            ):
                self._finalize_calibration()
            else:
                if had_prev and len(self._metrics) < 10000:
                    self._metrics.append(metric)
                return None

        new_state = "present" if metric > self._threshold else "absent"
        if new_state == self._state:
            return None
        self._state = new_state
        return {"ts": ts, "state": new_state}


def _epoch(v):
    """Epoch float via the shared evaluate_g2.parse_ts (single semantics:
    numbers, numeric strings, ISO8601; bools rejected there)."""
    from evaluate_g2 import parse_ts

    return parse_ts(v)


def replay_events(rows, calibration_secs=60.0, k=3.0):
    """Run recorded amplitudes through the presence heuristic (no UDP).

    Rows: {"ts": epoch|ISO, "node_id": int, "amplitudes": [float, ...]} —
    e.g. exported from CSIKit captures or a previous receiver run's debug
    dump. Returns G2-compatible events. Learning-path Stage 2 tie-in.
    `k` is the threshold multiplier (mean + k*std), defaulting to the
    heuristic's own 3.0.
    """
    heuristics = {}
    events = []
    for row in rows:
        nid = row.get("node_id", 0)
        h = heuristics.setdefault(nid, PresenceHeuristic(calibration_secs, k=k))
        ev = h.feed(row["amplitudes"], _epoch(row["ts"]), seq=row.get("seq"))
        if ev is not None:
            events.append({"ts": ev["ts"], "state": ev["state"], "node_id": nid})
    return events


def serve(
    bind,
    port,
    calibration_secs,
    out,
    duration=0.0,
    vitals_out=None,
    stats_out=None,
    allow_sources=(),
):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((bind, port))
    sock.settimeout(1.0)
    heuristics = {}
    _cal_printed = set()
    node_sources = {}
    ip_nodes = {}
    networks = [ipaddress.ip_network(c) for c in allow_sources]
    frames = bad = other = blocked = 0
    window_start = time.time()
    window_frames = 0
    node_window_frames = {}
    started = time.time()
    print(
        f"listening on {bind}:{port} (calibration {calibration_secs:.0f}s per node)",
        file=sys.stderr,
        flush=True,
    )
    if bind == "0.0.0.0":
        print(
            "warning: binding all interfaces — firewall UDP to your LAN "
            "only, never port-forward (docs/privacy.md)",
            file=sys.stderr,
            flush=True,
        )
    try:
        while True:
            if duration and time.time() - started >= duration:
                break
            try:
                data, addr = sock.recvfrom(65536)
            except socket.timeout:
                # Zero-frame windows still emit stats: silence must be
                # visible as 0 fps, not as a missing line (gate G1 gap check).
                now = time.time()
                if now - window_start >= 10.0:
                    print(
                        f"stats: 0.0 fps, frames={frames} bad={bad} other={other}",
                        file=sys.stderr,
                        flush=True,
                    )
                    if stats_out is not None:
                        stats_out.write(
                            json.dumps(
                                {
                                    "ts": round(now, 3),
                                    "fps": 0.0,
                                    "frames": frames,
                                    "bad": bad,
                                    "other": other,
                                    "nodes": {},
                                }
                            )
                            + "\n"
                        )
                        stats_out.flush()
                    window_start = now
                    window_frames = 0
                    node_window_frames = {}
                continue
            if networks and not any(
                ipaddress.ip_address(addr[0]) in n for n in networks
            ):
                blocked += 1
                continue
            frame = parse_frame(data)
            if frame is None:
                vitals = parse_vitals_packet(data)
                if vitals is not None:
                    other += 1
                    if vitals_out is not None:
                        rec = {"ts": round(time.time(), 3)}
                        rec.update(vitals)
                        vitals_out.write(json.dumps(rec) + "\n")
                        vitals_out.flush()
                else:
                    bad += 1
                continue
            frames += 1
            window_frames += 1
            node_window_frames[frame["node_id"]] = (
                node_window_frames.get(frame["node_id"], 0) + 1
            )
            _ips = node_sources.setdefault(frame["node_id"], set())
            if addr[0] not in _ips:
                if _ips:
                    print(
                        f"warning: node {frame['node_id']} arrived from multiple "
                        f"source IPs {sorted(_ips | {addr[0]})} — duplicate node_id?",
                        file=sys.stderr,
                        flush=True,
                    )
                _ips.add(addr[0])
            _nodes = ip_nodes.setdefault(addr[0], set())
            if frame["node_id"] not in _nodes:
                if _nodes:
                    print(
                        f"warning: source {addr[0]} sends multiple node_ids "
                        f"{sorted(_nodes | {frame['node_id']}, key=str)}",
                        file=sys.stderr,
                        flush=True,
                    )
                _nodes.add(frame["node_id"])
            now = time.time()
            h = heuristics.setdefault(
                frame["node_id"], PresenceHeuristic(calibration_secs)
            )
            event = h.feed(frame["amplitudes"], now, seq=frame["seq"])
            if h.calibration_info is not None and frame["node_id"] not in _cal_printed:
                _cal_printed.add(frame["node_id"])
                print(
                    f"calibration node {frame['node_id']}: {h.calibration_info}",
                    file=sys.stderr,
                    flush=True,
                )
            if event is not None:
                event = {
                    "ts": round(event["ts"], 3),
                    "state": event["state"],
                    "node_id": frame["node_id"],
                }
                out.write(json.dumps(event) + "\n")
                out.flush()
                print(
                    f"[{now:.0f}] node {frame['node_id']}: {event['state']}",
                    file=sys.stderr,
                    flush=True,
                )
            if now - window_start >= 10.0:
                pps = window_frames / (now - window_start)
                print(
                    f"stats: {pps:.1f} fps, frames={frames} bad={bad} other={other}",
                    file=sys.stderr,
                    flush=True,
                )
                if stats_out is not None:
                    stats_out.write(
                        json.dumps(
                            {
                                "ts": round(now, 3),
                                "fps": round(pps, 2),
                                "frames": frames,
                                "bad": bad,
                                "other": other,
                                "nodes": {
                                    str(nid): round(
                                        c / max(now - window_start, 0.001), 2
                                    )
                                    for nid, c in sorted(node_window_frames.items())
                                },
                            }
                        )
                        + "\n"
                    )
                    stats_out.flush()
                window_start = now
                window_frames = 0
                node_window_frames = {}
    except KeyboardInterrupt:
        pass
    finally:
        sock.close()
    print(
        f"done: frames={frames} bad={bad} other={other} blocked={blocked}",
        file=sys.stderr,
    )
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--calibration-secs", type=float, default=60.0)
    ap.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="stop after N seconds (0 = run until Ctrl-C)",
    )
    ap.add_argument(
        "--allow-source",
        action="append",
        default=[],
        metavar="CIDR",
        help="only accept frames from this source CIDR (repeatable); "
        "default: accept any sender on the bound interface",
    )
    ap.add_argument("--out", default=None, help="events JSONL path (default stdout)")
    ap.add_argument(
        "--replay",
        default=None,
        help="replay amplitudes JSONL ({ts,node_id,amplitudes}) "
        "through the heuristic instead of listening on UDP",
    )
    ap.add_argument(
        "--vitals-out",
        default=None,
        help="Tier-2 vitals packets JSONL path (default: count only)",
    )
    ap.add_argument(
        "--stats-out",
        default=None,
        help="machine-readable stats JSONL ({ts,fps,frames,bad,other}) "
        "for evaluate_g1.py (default: stderr text only)",
    )
    args = ap.parse_args(argv)
    if args.replay:
        try:
            rows = [
                json.loads(l)
                for l in Path(args.replay).read_text(encoding="utf-8").splitlines()
                if l.strip()
            ]
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        events = replay_events(rows, args.calibration_secs)
        dest = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
        for e in events:
            dest.write(json.dumps(e) + "\n")
        if args.out:
            dest.close()
        print(f"replayed {len(rows)} rows -> {len(events)} events", file=sys.stderr)
        return 0
    out = open(args.out, "a", encoding="utf-8") if args.out else sys.stdout
    vitals_out = (
        open(args.vitals_out, "a", encoding="utf-8") if args.vitals_out else None
    )
    stats_out = open(args.stats_out, "a", encoding="utf-8") if args.stats_out else None
    try:
        return serve(
            args.bind,
            args.port,
            args.calibration_secs,
            out,
            args.duration,
            vitals_out=vitals_out,
            stats_out=stats_out,
            allow_sources=args.allow_source,
        )
    finally:
        if args.out:
            out.close()
        if vitals_out:
            vitals_out.close()
        if stats_out:
            stats_out.close()


if __name__ == "__main__":
    sys.exit(main())
