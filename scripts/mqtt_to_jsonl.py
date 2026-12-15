#!/usr/bin/env python3
"""Capture MQTT presence/motion state changes into G2-compatible JSONL.

Closes the ESPectre/RuView-server recording gap in PLAN.md Step 4b:
subscribe to motion/presence topics (ESPHome, HA entities, or the
RuView MQTT publisher) and emit {"ts", "state", "node_id"} JSONL that
scripts/evaluate_g2.py consumes directly (node_id = topic, so several
sensors can share one file).

Payload handling (state changes only, duplicates suppressed per topic):
  on/present/motion/occupied/active/true/1 -> "present"
  off/absent/clear/away/empty/false/0       -> "absent"
  JSON objects: keys state/status/presence/occupied/value are unwrapped
  (string/number/bool values mapped the same way). Unknown -> ignored.
  node_id is the raw MQTT topic: untrusted text, never treat it as a path
  or a command.

Requires paho-mqtt (optional dependency, not stdlib):
  pip install paho-mqtt

Usage:
  python3 scripts/mqtt_to_jsonl.py --host 192.168.1.10 \
      --topic "esphome/presence-one/sensor/motion/state" \
      --out events-espectre.jsonl [--duration 600]
"""

import argparse
import json
import sys
import time

ON = {"on", "present", "motion", "occupied", "active", "true", "1"}
OFF = {"off", "absent", "clear", "away", "empty", "unoccupied", "false", "0"}
JSON_KEYS = ("state", "status", "presence", "occupied", "value")


def _from_value(v):
    if isinstance(v, bool):
        return "present" if v else "absent"
    if isinstance(v, (int, float)):
        return "present" if v == 1 else ("absent" if v == 0 else None)
    if isinstance(v, str):
        return payload_to_state(v)
    return None


def payload_to_state(payload) -> str | None:
    if payload is None:
        return None
    s = str(payload).strip().strip('"').lower()
    if s in ON:
        return "present"
    if s in OFF:
        return "absent"
    try:
        obj = json.loads(payload)
    except (ValueError, TypeError):
        return None
    if isinstance(obj, dict):
        for key in JSON_KEYS:
            if key in obj:
                mapped = _from_value(obj[key])
                if mapped is not None:
                    return mapped
        return None
    return _from_value(obj)


class StateTracker:
    """Per-topic dedupe: emit only on actual state change."""

    def __init__(self):
        self._last = {}

    def feed(self, topic, payload, ts):
        state = payload_to_state(payload)
        if state is None or self._last.get(topic) == state:
            return None
        self._last[topic] = state
        return {"ts": ts, "state": state, "node_id": topic}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", required=True)
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--topic", required=True, help="MQTT topic/filter to subscribe")
    ap.add_argument(
        "--username-env",
        default=None,
        help="env var holding MQTT username (never a literal)",
    )
    ap.add_argument(
        "--password-env",
        default=None,
        help="env var holding MQTT password (never a literal)",
    )
    ap.add_argument(
        "--tls-ca",
        default=None,
        help="CA bundle path to enable TLS (use with --port 8883)",
    )
    ap.add_argument("--out", default=None, help="events JSONL path (default stdout)")
    ap.add_argument(
        "--duration", type=float, default=0.0, help="seconds (0 = until Ctrl-C)"
    )
    args = ap.parse_args(argv)

    try:
        import paho.mqtt.client as mqtt
    except ImportError:
        print(
            "paho-mqtt not installed. Install with: pip install paho-mqtt",
            file=sys.stderr,
        )
        return 2

    out = open(args.out, "a", encoding="utf-8") if args.out else sys.stdout
    tracker = StateTracker()

    def on_message(_client, _userdata, msg):
        payload = msg.payload.decode("utf-8", errors="replace")
        event = tracker.feed(msg.topic, payload, round(time.time(), 3))
        if event is not None:
            out.write(json.dumps(event) + "\n")
            out.flush()
            print(
                f"{event['ts']}: {event['node_id']} -> {event['state']}",
                file=sys.stderr,
                flush=True,
            )

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_message = on_message
    if args.tls_ca:
        client.tls_set(ca_certs=args.tls_ca)
    if args.username_env:
        import os

        client.username_pw_set(
            os.environ.get(args.username_env, ""),
            os.environ.get(args.password_env, "") if args.password_env else None,
        )
    if not args.tls_ca and not args.username_env:
        print(
            "warning: plaintext/unauthenticated MQTT — forged events would "
            "enter gate scoring. Use --tls-ca (port 8883) and/or "
            "--username-env/--password-env on shared networks.",
            file=sys.stderr,
            flush=True,
        )
    client.connect(args.host, args.port)
    client.subscribe(args.topic)
    client.loop_start()
    print(
        f"subscribed {args.topic} on {args.host}:{args.port}",
        file=sys.stderr,
        flush=True,
    )
    try:
        if args.duration > 0:
            time.sleep(args.duration)
        else:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()
        if args.out:
            out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
