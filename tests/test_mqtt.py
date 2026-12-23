"""Tests for the stdlib MQTT publisher and Home Assistant bridge."""

from __future__ import annotations

import json
import socket
import threading
import unittest

from wraith.mqtt import (
    HomeAssistantBridge,
    MqttClient,
    encode_connect,
    encode_disconnect,
    encode_pingreq,
    encode_publish,
    parse_connack,
    remaining_length,
)


class WireEncodingTests(unittest.TestCase):
    def test_remaining_length_boundaries(self):
        self.assertEqual(remaining_length(0), b"\x00")
        self.assertEqual(remaining_length(127), b"\x7f")
        self.assertEqual(remaining_length(128), b"\x80\x01")
        self.assertEqual(remaining_length(16383), b"\xff\x7f")
        self.assertEqual(remaining_length(16384), b"\x80\x80\x01")
        with self.assertRaises(ValueError):
            remaining_length(-1)

    def test_connect_flags_and_fields(self):
        bare = encode_connect("cid")
        self.assertEqual(bare[0], 0x10)
        self.assertIn(b"MQTT", bare)
        self.assertIn(b"\x04\x02", bare)          # level 4, clean session
        with_auth = encode_connect("cid", username="u", password="p")
        self.assertIn(b"\x04\xc2", with_auth)     # username + password flags
        self.assertIn(b"u", with_auth)
        self.assertIn(b"p", with_auth)

    def test_publish_and_control_packets(self):
        pub = encode_publish("a/b", "hi")
        self.assertEqual(pub[0], 0x30)
        self.assertIn(b"\x00\x03a/b", pub)
        self.assertTrue(pub.endswith(b"hi"))
        self.assertEqual(encode_publish("t", b"x", retain=True)[0], 0x31)
        self.assertEqual(encode_pingreq(), b"\xc0\x00")
        self.assertEqual(encode_disconnect(), b"\xe0\x00")

    def test_parse_connack(self):
        self.assertTrue(parse_connack(b"\x20\x02\x00\x00"))
        self.assertFalse(parse_connack(b"\x20\x02\x00\x05"))  # bad credentials
        self.assertFalse(parse_connack(b""))


class _FakeBroker(threading.Thread):
    """Accepts clients, acknowledges CONNECT, records what they send."""

    def __init__(self, accepts: int = 1):
        super().__init__(daemon=True)
        self.accepts = accepts
        self.accepted = 0
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(2)
        self.port = self.srv.getsockname()[1]
        self.received = bytearray()
        self._done = threading.Event()

    def run(self):
        try:
            for _ in range(self.accepts):
                conn, _ = self.srv.accept()
                self.accepted += 1
                conn.settimeout(5)
                conn.sendall(b"\x20\x02\x00\x00")  # CONNACK
                while True:
                    data = conn.recv(4096)
                    if not data:
                        break
                    self.received.extend(data)
                    if data[:1] == b"\xe0":        # DISCONNECT
                        break
                conn.close()
        except OSError:
            pass
        finally:
            self._done.set()

    def wait(self, timeout=5.0):
        return self._done.wait(timeout)

    def close(self):
        try:
            self.srv.close()
        except OSError:
            pass


class MqttClientTests(unittest.TestCase):
    def test_connect_publish_and_close_against_fake_broker(self):
        broker = _FakeBroker()
        broker.start()
        client = MqttClient("127.0.0.1", broker.port, timeout=3.0)
        try:
            self.assertTrue(client.connect())
            self.assertTrue(client.connected)
            self.assertTrue(client.publish("wraith/test", "hello", retain=True))
            self.assertEqual(client.published, 1)
        finally:
            client.close()
            broker.wait()
            broker.close()
        wire = bytes(broker.received)
        self.assertIn(b"MQTT", wire)
        self.assertIn(b"wraith/test", wire)
        self.assertIn(b"hello", wire)

    def test_unreachable_broker_fails_cleanly(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()  # nothing is listening there now
        client = MqttClient("127.0.0.1", port, timeout=0.5)
        self.assertFalse(client.connect())
        self.assertFalse(client.publish("x", "y"))

    def test_reconnects_after_a_dropped_connection(self):
        broker = _FakeBroker(accepts=2)
        broker.start()
        client = MqttClient("127.0.0.1", broker.port, timeout=1.0)
        client.reconnect_interval = 0.0
        try:
            self.assertTrue(client.connect())
            self.assertTrue(client.publish("t", "1"))
            # Simulate the broker dropping the socket.
            with client._lock:
                client._sock.close()
                client._sock = None
            client.connected = False
            self.assertTrue(client.publish("t", "2"))  # heals itself
        finally:
            client.close()
            broker.wait()
            broker.close()
        self.assertGreaterEqual(broker.accepted, 2)

    def test_reconnect_is_rate_limited(self):
        client = MqttClient("127.0.0.1", 1, timeout=0.1)
        client.reconnect_interval = 3600.0
        calls = []
        client.connect = lambda: (calls.append(1), False)[1]
        self.assertFalse(client.publish("x", "y"))
        self.assertFalse(client.publish("x", "y"))
        self.assertEqual(len(calls), 1)  # second attempt is suppressed


class _FakeClient:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, retain=False):
        self.sent.append((topic, payload, retain))
        return True

    def close(self):
        pass


class HomeAssistantBridgeTests(unittest.TestCase):
    def test_announces_discovery_entities(self):
        fake = _FakeClient()
        HomeAssistantBridge(fake)
        topics = [t for t, _p, _r in fake.sent]
        self.assertIn("homeassistant/binary_sensor/wraith/presence/config", topics)
        self.assertIn("homeassistant/sensor/wraith/breathing/config", topics)
        self.assertIn("wraith/availability", topics)
        presence = next(p for t, p, _r in fake.sent
                        if t == "homeassistant/binary_sensor/wraith/presence/config")
        cfg = json.loads(presence)
        self.assertEqual(cfg["device_class"], "occupancy")
        self.assertIn("value_template", cfg)
        self.assertEqual(cfg["device"]["identifiers"], ["wraith"])

    def test_state_is_throttled_and_trimmed(self):
        fake = _FakeClient()
        bridge = HomeAssistantBridge(fake, min_interval=60.0)
        base = len(fake.sent)
        bridge({"state": "MOTION", "energy": 0.5, "links": [{"x": 1}],
                "sectors": [1, 2, 3],
                "csi": {"breathing_bpm": 15.0, "subcarriers": 52, "junk": 1}})
        bridge({"state": "MOTION", "energy": 0.6})  # throttled
        self.assertEqual(len(fake.sent), base + 1)
        topic, payload, retain = fake.sent[-1]
        self.assertEqual(topic, "wraith/state")
        self.assertTrue(retain)
        data = json.loads(payload)
        self.assertNotIn("links", data)
        self.assertNotIn("sectors", data)
        self.assertEqual(data["csi"]["subcarriers"], 52)
        self.assertNotIn("junk", data["csi"])

    def test_events_are_always_forwarded(self):
        fake = _FakeClient()
        bridge = HomeAssistantBridge(fake, min_interval=60.0)
        base = len(fake.sent)
        bridge({"_event": "transition", "detail": "EMPTY->MOTION", "ts": 1.0})
        self.assertEqual(len(fake.sent), base + 1)
        self.assertEqual(fake.sent[-1][0], "wraith/event")
        self.assertIn("EMPTY->MOTION", fake.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
