"""Minimal MQTT 3.1.1 publisher + Home Assistant discovery (stdlib only).

Wraith is local-only; this is the opt-in bridge that lets Home Assistant see
presence and motion without the hardware lane. Only QoS 0 is used: sensing
state is periodic and idempotent, so a lost message is replaced by the next
one and there is no need for acknowledgements or a persistent session.

The wire encoder is pure and unit-testable; the client is a thin socket
wrapper. Credentials come from a file or an environment variable, never from
the command line (so they cannot leak through process listings or shell
history).
"""

from __future__ import annotations

import json
import os
import socket
import struct
import threading
import time
from typing import Optional

PROTOCOL_NAME = "MQTT"
PROTOCOL_LEVEL = 4  # MQTT 3.1.1


# --------------------------------------------------------------------------
# wire encoding (pure functions)
# --------------------------------------------------------------------------
def _utf8(value: str) -> bytes:
    raw = str(value).encode("utf-8")
    if len(raw) > 0xFFFF:
        raise ValueError("MQTT string exceeds 65535 bytes")
    return struct.pack("!H", len(raw)) + raw


def remaining_length(n: int) -> bytes:
    """MQTT variable-length integer (1-4 bytes)."""
    if n < 0:
        raise ValueError("remaining length must be >= 0")
    out = bytearray()
    while True:
        digit = n % 128
        n //= 128
        if n:
            out.append(digit | 0x80)
        else:
            out.append(digit)
            return bytes(out)


def encode_connect(client_id: str, username: Optional[str] = None,
                   password: Optional[str] = None, keepalive: int = 30,
                   clean_session: bool = True) -> bytes:
    flags = 0x02 if clean_session else 0x00
    payload = _utf8(client_id)
    if username is not None:
        flags |= 0x80
        payload += _utf8(username)
        if password is not None:
            flags |= 0x40
            payload += _utf8(password)
    body = (_utf8(PROTOCOL_NAME) + bytes([PROTOCOL_LEVEL, flags])
            + struct.pack("!H", max(0, min(int(keepalive), 0xFFFF))) + payload)
    return b"\x10" + remaining_length(len(body)) + body


def encode_publish(topic: str, payload, retain: bool = False) -> bytes:
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    body = _utf8(topic) + bytes(payload)
    header = 0x30 | (0x01 if retain else 0x00)  # PUBLISH, QoS 0
    return bytes([header]) + remaining_length(len(body)) + body


def encode_pingreq() -> bytes:
    return b"\xc0\x00"


def encode_disconnect() -> bytes:
    return b"\xe0\x00"


def parse_connack(data: bytes) -> bool:
    """True when the broker accepted the connection (return code 0)."""
    return len(data) >= 4 and data[0] == 0x20 and data[3] == 0


# --------------------------------------------------------------------------
# client
# --------------------------------------------------------------------------
class MqttClient:
    def __init__(self, host: str, port: int = 1883, client_id: str = "wraith",
                 username: Optional[str] = None, password: Optional[str] = None,
                 keepalive: int = 30, timeout: float = 5.0):
        self.host = host
        self.port = int(port)
        self.client_id = client_id
        self.username = username
        self.password = password
        self.keepalive = keepalive
        self.timeout = timeout
        self.connected = False
        self.published = 0
        self.reconnect_interval = 5.0
        self._last_attempt = -1e9
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()

    def connect(self) -> bool:
        self.close()
        try:
            sock = socket.create_connection((self.host, self.port),
                                            timeout=self.timeout)
            sock.sendall(encode_connect(self.client_id, self.username,
                                        self.password, self.keepalive))
            sock.settimeout(self.timeout)
            reply = sock.recv(4)
            if not parse_connack(reply):
                sock.close()
                return False
        except OSError:
            return False
        with self._lock:
            self._sock = sock
            self.connected = True
        return True

    def ensure_connected(self) -> bool:
        """Reconnect at most once per ``reconnect_interval`` seconds.

        Called from publish so a broker restart heals by itself instead of
        silently dropping every later message.
        """
        if self.connected:
            return True
        now = time.monotonic()
        with self._lock:
            if now - self._last_attempt < self.reconnect_interval:
                return False
            self._last_attempt = now
        return self.connect()

    def publish(self, topic: str, payload, retain: bool = False) -> bool:
        if not self.connected:
            self.ensure_connected()
        with self._lock:
            if self._sock is None:
                return False
            try:
                self._sock.sendall(encode_publish(topic, payload, retain))
                self.published += 1
                return True
            except OSError:
                self.connected = False
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
                return False

    def ping(self) -> bool:
        with self._lock:
            if self._sock is None:
                return False
            try:
                self._sock.sendall(encode_pingreq())
                return True
            except OSError:
                return False

    def close(self) -> None:
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.sendall(encode_disconnect())
                except OSError:
                    pass
                try:
                    self._sock.close()
                except OSError:
                    pass
                self._sock = None
            self.connected = False


def password_from(source_file: Optional[str] = None,
                  env: str = "WRAITH_MQTT_PASSWORD") -> Optional[str]:
    """Read a broker password from a file (preferred) or the environment."""
    if source_file:
        try:
            with open(source_file, "r", encoding="utf-8") as f:
                return f.read().strip() or None
        except OSError:
            return None
    return os.environ.get(env) or None


# --------------------------------------------------------------------------
# Home Assistant discovery bridge
# --------------------------------------------------------------------------
class HomeAssistantBridge:
    """Engine listener that mirrors Wraith state into Home Assistant over MQTT.

    Announces a small device with discovery payloads, then publishes the
    snapshot JSON at most once per ``min_interval`` seconds (events are always
    forwarded). Everything is plain JSON over QoS 0.
    """

    def __init__(self, client: MqttClient, node: str = "wraith",
                 discovery_prefix: str = "homeassistant",
                 topic: Optional[str] = None, min_interval: float = 1.0,
                 version: str = ""):
        self.client = client
        self.node = node
        self.discovery_prefix = discovery_prefix.strip("/")
        self.topic = topic or node
        self.min_interval = max(0.2, float(min_interval))
        self.version = version
        self._last_state = 0.0
        self.announce()

    # -- topics ---------------------------------------------------------
    @property
    def state_topic(self) -> str:
        return f"{self.topic}/state"

    @property
    def event_topic(self) -> str:
        return f"{self.topic}/event"

    @property
    def availability_topic(self) -> str:
        return f"{self.topic}/availability"

    def _device(self) -> dict:
        return {
            "identifiers": [self.node],
            "name": "Wraith",
            "manufacturer": "Wraith (wraith-wifi-sensing)",
            "model": "WiFi sensing",
            "sw_version": self.version or "dev",
        }

    def _config_topic(self, component: str, object_id: str) -> str:
        return f"{self.discovery_prefix}/{component}/{self.node}/{object_id}/config"

    # -- discovery ------------------------------------------------------
    def announce(self) -> None:
        """Publish discovery configs, one per entity."""
        device = self._device()
        entities = [
            ("binary_sensor", "presence", {
                "name": "Presence",
                "unique_id": f"{self.node}_presence",
                "state_topic": self.state_topic,
                "value_template": "{{ 'ON' if value_json.state in ['STILL','MOTION','ACTIVE'] else 'OFF' }}",
                "device_class": "occupancy",
                "availability_topic": self.availability_topic,
            }),
            ("sensor", "state", {
                "name": "Room state",
                "unique_id": f"{self.node}_state",
                "state_topic": self.state_topic,
                "value_template": "{{ value_json.state }}",
                "icon": "mdi:motion-sensor",
            }),
            ("sensor", "motion_energy", {
                "name": "Motion energy",
                "unique_id": f"{self.node}_energy",
                "state_topic": self.state_topic,
                "value_template": "{{ value_json.energy | round(4) }}",
                "unit_of_measurement": "",
                "state_class": "measurement",
            }),
            ("sensor", "anomaly_z", {
                "name": "Anomaly z-score",
                "unique_id": f"{self.node}_z",
                "state_topic": self.state_topic,
                "value_template": "{{ value_json.z | round(2) }}",
                "state_class": "measurement",
            }),
            ("sensor", "links", {
                "name": "Access points",
                "unique_id": f"{self.node}_links",
                "state_topic": self.state_topic,
                "value_template": "{{ value_json.n_links }}",
                "state_class": "measurement",
            }),
        ]
        # Breathing only exists when genuine CSI is flowing; announce it when
        # the snapshot carries a CSI object at all, and let availability hide it.
        entities.append(("sensor", "breathing", {
            "name": "Breathing (CSI heuristic)",
            "unique_id": f"{self.node}_breathing",
            "state_topic": self.state_topic,
            "value_template": "{{ value_json.csi.breathing_bpm | default(0) | round(1) }}",
            "unit_of_measurement": "bpm",
            "state_class": "measurement",
            "icon": "mdi:lungs",
        }))
        for component, object_id, cfg in entities:
            cfg = dict(cfg)
            cfg["device"] = device
            self.client.publish(self._config_topic(component, object_id),
                                json.dumps(cfg), retain=True)
        self.client.publish(self.availability_topic, "online", retain=True)

    # -- engine listener ------------------------------------------------
    def __call__(self, payload: dict) -> None:
        if "_event" in payload:
            self.client.publish(self.event_topic, json.dumps(payload))
            return
        now = time.time()
        if now - self._last_state < self.min_interval:
            return
        self._last_state = now
        # Trim the heavy per-link CSI arrays: HA only needs the scalars.
        slim = {k: v for k, v in payload.items()
                if k not in ("links", "sectors", "spectrum", "ruview_note")}
        csi = payload.get("csi") or {}
        if csi:
            slim["csi"] = {k: csi.get(k) for k in
                           ("active", "breathing_bpm", "breathing_conf",
                            "subcarriers", "motion", "synthetic")}
        self.client.publish(self.state_topic, json.dumps(slim), retain=True)

    def close(self) -> None:
        self.client.publish(self.availability_topic, "offline", retain=True)
        self.client.close()
