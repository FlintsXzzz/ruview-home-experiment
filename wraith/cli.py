"""Wraith command-line entry point.

Examples
--------
    wraith                     # auto-detect WiFi, open dashboard
    wraith --simulate          # preview with the physics simulator
    wraith --backend ping      # universal gateway-jitter fallback
    wraith --calibrate 45      # longer baseline learning
    wraith --only-connected    # ignore neighbour/virtual APs
    wraith --record room.jsonl # capture a session for replay
    wraith --replay room.jsonl # replay it anywhere, no radio
    wraith --backend udp --udp-port 5005   # ingest external radio nodes
    wraith --doctor            # diagnose this machine
    wraith --port 9000 --no-browser
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser

from . import __version__
from .capture import select_backend
from .capture.nexmon import NexmonPcapCsiSource
from .capture.record import RecordBackend, ReplayBackend
from .capture.ruview_csi import probe as probe_ruview
from .csi import DemoCsiSource, FileCsiSource, UdpCsiSource
from .engine import SensingEngine
from .notify import WebhookNotifier
from .server import make_server
from .state import StateConfig
from .store import Store

_BANNER = r"""
  W R A I T H  ·  WiFi presence & motion sensing
  no camera · no wearable · no extra hardware
  RSSI everywhere · CSI when the radio provides it
"""

_LOOPBACK = ("127.0.0.1", "localhost", "::1", "")


def _safe_console() -> None:
    """Degrade gracefully on legacy console encodings (Windows cp1252/cp437).

    The CLI prints a few non-ASCII glyphs (▶, ✓, ✗, …). A piped or legacy
    console must never turn that into a UnicodeEncodeError.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wraith",
        description="Turn your laptop's WiFi into a live motion/presence radar.")
    p.add_argument("--version", action="version",
                   version=f"%(prog)s {__version__}")
    p.add_argument("--backend", default="auto",
                   choices=["auto", "linux", "macos", "windows", "ping",
                            "udp", "simulate"],
                   help="capture backend (default: auto-detect)")
    p.add_argument("--simulate", action="store_true",
                   help="run the built-in physics simulator (no radio needed)")
    p.add_argument("--iface", default=None, help="WiFi interface name override")
    p.add_argument("--ignore-bssid", action="append", default=[],
                   metavar="BSSID",
                   help="skip this AP/BSSID before fusion (repeatable)")
    p.add_argument("--only-connected", action="store_true",
                   help="track only the AP the interface is associated with")
    p.add_argument("--ping-host", default=None,
                   help="host for the ping fallback (default: gateway)")
    p.add_argument("--allow-sudo", action="store_true",
                   help="macOS: permit `sudo wdutil` for faster RSSI")
    p.add_argument("--udp-port", type=int, default=5005,
                   help="UDP feed listen port for --backend udp (default 5005)")
    p.add_argument("--udp-ttl", type=float, default=10.0,
                   help="seconds before an idle UDP link expires (default 10)")
    p.add_argument("--csi-file", default=None, metavar="PATH",
                   help="consume CSI rows (JSONL) written by csi_receiver/scope")
    p.add_argument("--csi-follow", action="store_true",
                   help="with --csi-file: tail the file from EOF")
    p.add_argument("--csi-udp", type=int, default=None, metavar="PORT",
                   help="consume JSON CSI rows over UDP")
    p.add_argument("--csi-nexmon", default=None, metavar="PATH",
                   help="read Nexmon CSI from a classic pcap capture")
    p.add_argument("--nexmon-chip", default="int16",
                   choices=["int16", "4339", "43455c0"],
                   help="Nexmon chip encoding (float chips must be exported "
                        "with csiread first)")
    p.add_argument("--csi-demo", action="store_true",
                   help="scripted synthetic CSI preview (labelled [synthetic])")
    p.add_argument("--interval", type=float, default=0.4,
                   help="seconds between samples (default 0.4; lower also "
                        "raises the Nyquist limit for cadence estimates)")
    p.add_argument("--calibrate", type=float, default=None,
                   help="baseline calibration seconds (default 30, or 0 with "
                        "--load-calibration)")
    p.add_argument("--save-calibration", default=None, metavar="PATH",
                   help="write the learned baseline/noise floors to PATH")
    p.add_argument("--load-calibration", default=None, metavar="PATH",
                   help="warm-start from a saved calibration file")
    p.add_argument("--record", default=None, metavar="PATH",
                   help="append every captured sample to a JSONL file")
    p.add_argument("--replay", default=None, metavar="PATH",
                   help="replay a JSONL recording instead of reading a radio")
    p.add_argument("--replay-speed", type=float, default=1.0,
                   help="replay timing multiplier (default 1.0)")
    p.add_argument("--replay-loop", action="store_true",
                   help="loop a replay recording forever")
    p.add_argument("--webhook", action="append", default=[], metavar="URL",
                   help="POST transition/anomaly events to this http(s) URL "
                        "(repeatable)")
    p.add_argument("--mqtt-host", default=None,
                   help="MQTT broker host; enables Home Assistant discovery")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--mqtt-user", default=None)
    p.add_argument("--mqtt-password-file", default=None, metavar="PATH",
                   help="broker password file (or set WRAITH_MQTT_PASSWORD)")
    p.add_argument("--mqtt-topic", default=None,
                   help="base topic (default: wraith)")
    p.add_argument("--mqtt-discovery-prefix", default="homeassistant")
    p.add_argument("--db", default="wraith.db", help="SQLite log path")
    p.add_argument("--no-store", action="store_true", help="disable logging")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8731)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--headless", action="store_true",
                   help="no server/UI; print state to the terminal")
    p.add_argument("--json", action="store_true",
                   help="with --headless: emit one JSON object per line")
    p.add_argument("--doctor", action="store_true",
                   help="diagnose this machine's sensing capabilities and exit")
    return p


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    _safe_console()
    args.interval = max(0.05, float(args.interval))

    if args.doctor:
        from .doctor import main as doctor_main
        return doctor_main()

    print(_BANNER)

    if args.replay:
        backend = ReplayBackend(args.replay, loop=args.replay_loop,
                                speed=args.replay_speed)
        if not backend.available():
            print(f"  ✗ replay file has no usable samples: {args.replay}",
                  file=sys.stderr)
            return 2
    else:
        kind = "simulate" if args.simulate else args.backend
        try:
            backend = select_backend(
                kind=kind, iface=args.iface, allow_sudo=args.allow_sudo,
                ping_host=args.ping_host, ignore_bssids=args.ignore_bssid,
                only_connected=args.only_connected,
                udp_port=args.udp_port, udp_ttl=args.udp_ttl)
        except RuntimeError as e:
            print(f"  ✗ {e}", file=sys.stderr)
            return 2

    if args.record:
        backend = RecordBackend(backend, args.record)

    csi_source = None
    if args.csi_file:
        try:
            csi_source = FileCsiSource(args.csi_file, follow=args.csi_follow)
        except OSError as e:
            print(f"  ✗ cannot read CSI file: {e}", file=sys.stderr)
            return 2
    elif args.csi_nexmon:
        try:
            csi_source = NexmonPcapCsiSource(args.csi_nexmon,
                                             chip=args.nexmon_chip)
        except (OSError, ValueError) as e:
            print(f"  ✗ cannot read Nexmon pcap: {e}", file=sys.stderr)
            return 2
    elif args.csi_udp is not None:
        src = UdpCsiSource(port=args.csi_udp)
        if not src.available():
            print(f"  ✗ cannot bind CSI UDP port {args.csi_udp}", file=sys.stderr)
            return 2
        csi_source = src
    elif args.csi_demo:
        csi_source = DemoCsiSource()

    calibrate = args.calibrate
    if calibrate is None:
        calibrate = 0.0 if args.load_calibration else 30.0
    calibrate = max(0.0, float(calibrate))

    rv = probe_ruview()
    print(f"  capture backend : {backend.name} — {backend.description}")
    print(f"  RuView CSI core : {'detected v'+str(rv.version) if rv.installed else 'not installed'}")
    print(f"  sample interval : {args.interval:.2f}s   calibration: {calibrate:.0f}s")
    if backend.quantity == "proxy":
        print("  note            : using ping-jitter proxy (no RSSI tool found)")
    if csi_source is not None:
        tag = " [synthetic - not evidence]" if csi_source.synthetic else ""
        print(f"  csi source      : {csi_source.name}{tag}")
    print()

    store = None if args.no_store else Store(args.db)
    notifier = WebhookNotifier(args.webhook) if args.webhook else None
    mqtt_bridge = None
    if args.mqtt_host:
        from .mqtt import HomeAssistantBridge, MqttClient, password_from
        client = MqttClient(
            args.mqtt_host, args.mqtt_port, username=args.mqtt_user,
            password=password_from(args.mqtt_password_file))
        if client.connect():
            mqtt_bridge = HomeAssistantBridge(
                client, topic=args.mqtt_topic,
                discovery_prefix=args.mqtt_discovery_prefix,
                version=__version__)
            print(f"  mqtt            : {args.mqtt_host}:{args.mqtt_port} "
                  f"(Home Assistant discovery on)")
        else:
            print(f"  ! mqtt: could not connect to {args.mqtt_host}:"
                  f"{args.mqtt_port} - continuing without it", file=sys.stderr)
    engine = SensingEngine(
        backend=backend, store=store, interval=args.interval,
        calibrate_seconds=calibrate, state_cfg=StateConfig(),
        ruview_note=rv.note, ruview_installed=rv.installed,
        calibration_load=args.load_calibration,
        calibration_save=args.save_calibration,
        csi_source=csi_source)
    if notifier:
        engine.add_listener(notifier)
    if mqtt_bridge:
        engine.add_listener(mqtt_bridge)
    engine.start()

    if args.headless:
        try:
            return _headless_loop(engine, as_json=args.json)
        finally:
            engine.stop()
            if mqtt_bridge:
                mqtt_bridge.close()
            if notifier:
                notifier.close()
            if store:
                store.close()

    httpd = make_server(engine, store, host=args.host, port=args.port)
    port = httpd.server_address[1]
    url = f"http://{args.host}:{port}/"
    print(f"  ▶ dashboard live at  {url}")
    if args.host not in _LOOPBACK:
        print("  ⚠ bound beyond localhost: the dashboard is unauthenticated")
    print("    (Ctrl-C to stop)\n")
    if not args.no_browser:
        timer = threading.Timer(0.8, lambda: _open(url))
        timer.daemon = True
        timer.start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopping…")
    finally:
        httpd.stop_event.set()
        httpd.shutdown()
        httpd.server_close()
        engine.stop()
        if mqtt_bridge:
            mqtt_bridge.close()
        if notifier:
            notifier.close()
        if store:
            store.close()
    return 0


def _open(url):
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _bar_char() -> str:
    """Block glyph when the console can encode it, ASCII otherwise."""
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "█".encode(enc)
        return "█"
    except (UnicodeEncodeError, LookupError):
        return "#"


def _headless_loop(engine, as_json: bool = False) -> int:
    try:
        while True:
            s = engine.get_snapshot()
            if as_json:
                keys = ("ts", "state", "energy", "z", "dwell", "n_links",
                        "n_reliable", "calibrating", "calib_remaining",
                        "sector", "sector_conf", "sectors")
                data = {k: s.get(k) for k in keys}
                csi = s.get("csi") or {}
                if csi.get("active"):
                    data["csi"] = {k: csi.get(k) for k in (
                        "active", "synthetic", "subcarriers", "fs",
                        "nyquist_hz", "motion", "breathing_bpm",
                        "breathing_conf", "doppler_hz")}
                print(json.dumps(data, sort_keys=True), flush=True)
            else:
                bar = _bar_char() * int(min(1.0, s.get("energy", 0)) * 30)
                cal = " [calibrating]" if s.get("calibrating") else ""
                sys.stdout.write(
                    f"\r{s.get('state','?'):>7}  energy {s.get('energy',0):.3f} "
                    f"|{bar:<30}| links {s.get('n_links',0)}{cal}   ")
                sys.stdout.flush()
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n  stopping…")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
