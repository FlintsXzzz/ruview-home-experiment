#!/usr/bin/env python3
"""UDP traffic generator to stimulate CSI capture on an ESP32 node.

ESP32 CSI is captured from received WiFi frames; a quiet AP may yield
very low CSI rates. Sending steady UDP traffic to the node (or to a
busy client on the same AP) raises frame cadence. This is the small
local equivalent of upstream's scripts/csi-udp-poke.py.

Usage:
  python3 scripts/csi_poke.py 192.168.1.20 --hz 50 --seconds 60
  python3 scripts/csi_poke.py 192.168.1.20 --port 5005 --hz 20 --seconds 30
"""

import argparse
import socket
import sys
import time

PAYLOAD = b"\x00" * 64


MAX_HZ = 1000.0
MAX_SECONDS = 3600.0


def poke(target_ip: str, port: int, hz: float, seconds: float) -> int:
    if hz <= 0 or seconds <= 0:
        raise ValueError("hz and seconds must be positive")
    if hz > MAX_HZ:
        raise ValueError(f"hz must be <= {MAX_HZ:g} (refusing UDP flood)")
    if seconds > MAX_SECONDS:
        raise ValueError(f"seconds must be <= {MAX_SECONDS:g}")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent = 0
    deadline = time.time() + seconds
    interval = 1.0 / hz
    try:
        while time.time() < deadline:
            sock.sendto(PAYLOAD, (target_ip, port))
            sent += 1
            time.sleep(interval)
    finally:
        sock.close()
    return sent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("target_ip")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--hz", type=float, default=50.0)
    ap.add_argument("--seconds", type=float, default=60.0)
    args = ap.parse_args(argv)
    try:
        sent = poke(args.target_ip, args.port, args.hz, args.seconds)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"sent {sent} UDP datagrams to {args.target_ip}:{args.port} "
        f"at ~{args.hz:g} Hz for {args.seconds:g}s"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
