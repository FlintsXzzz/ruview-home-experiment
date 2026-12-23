"""Loopback test for scripts/csi_poke.py."""

import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import csi_poke


class TestPoke(unittest.TestCase):
    def test_sends_datagrams_loopback(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.settimeout(0.5)
        try:
            sent = csi_poke.poke("127.0.0.1", port, hz=200.0, seconds=0.5)
            # Sleep granularity differs per OS (macOS is coarser), so the exact
            # rate is not the contract - loopback delivery is.
            self.assertGreaterEqual(sent, 10)
            received = 0
            try:
                while True:
                    sock.recvfrom(2048)
                    received += 1
            except socket.timeout:
                pass
            self.assertGreaterEqual(received, min(sent, 10))
        finally:
            sock.close()

    def test_rejects_nonpositive(self):
        with self.assertRaises(ValueError):
            csi_poke.poke("127.0.0.1", 5005, hz=0, seconds=1)


if __name__ == "__main__":
    unittest.main()
