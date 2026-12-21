#!/usr/bin/env python3
"""Synthetic ADR-018 CSI node: real datagrams, no radio. Tier: [synthetic].

Emits the exact binary frames RuView's ESP32-S3 firmware streams to
UDP:5005 (ADR-018), so the whole chain can be exercised before any board is
soldered: this script -> RavenScope CSI backend -> dashboard, and
-> recorded JSONL -> scripts/scope.py --follow.

Nothing emitted here is evidence. It is a wire-format and DSP-plumbing test
double: the amplitudes are a hand-written standing-wave pattern plus optional
body modulation, not a measurement. Evidence tiers still come from real
boards ([measured]) or from gate scripts run on real captures.

Usage:
  python3 scripts/fake_csi_node.py                      # empty room, forever
  python3 scripts/fake_csi_node.py --scenario walk       # continuous motion
  python3 scripts/fake_csi_node.py --scenario cycle --seconds 60
  python3 scripts/fake_csi_node.py --nodes 3 --hz 20 --host 127.0.0.1

Prints one status line per second to stdout. Ctrl-C stops it.
"""

import argparse
import math
import random
import socket
import struct
import sys
import time

MAGIC = 0xC5110001
HEADER_FMT = "<I BB H I I b b B B"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5005
DEFAULT_N_SUB = 64
EMPTY_SECONDS = 20.0
WALK_SECONDS = 12.0
NODE_ID_MAX = 255


def synthesize(k, t, scenario, rng):
    """Amplitude for subcarrier k at time t (linear CSI units, 1..127).

    Empty room: a static standing-wave shape (per-subcarrier offset) plus
    small receiver noise, which is what a quiet channel looks like.

    Walk: the same shape with a slow travelling ripple localised in a
    subcarrier band — the cartoon of a body moving through the fresnel zone.
    The point is that *variance* rises, which is all this repo claims.
    """
    shape = 38.0 + 6.0 * math.sin(2.0 * math.pi * k / 16.0 + 0.7)
    value = shape + rng.gauss(0.0, 0.35)
    if scenario == "walk":
        # Common-mode gain modulation with a subcarrier shape. The shape is
        # all-positive on purpose: a body changing the aggregate path moves
        # every subcarrier the same sign, so the modulation survives averaging
        # across subcarriers. A phase-rotated ripple (subcarriers moving in and
        # out of step) cancels in the mean and is only visible at
        # --csi-granularity subcarrier — see docs/integrations/ravenscope-csi.md.
        k0 = 20.0 + 14.0 * math.sin(2.0 * math.pi * 0.07 * t)
        shape = 0.45 + 0.55 * math.cos((k - k0) / 9.0)
        value += 6.0 * shape * math.sin(2.0 * math.pi * 0.35 * t)
        value += rng.gauss(0.0, 0.55)
    return max(1.0, min(127.0, value))


def encode_frame(
    node_id,
    amplitudes,
    seq,
    freq_mhz=2412,
    rssi=-45,
    noise_floor=-92,
    ppdu=1,
    flags=0,
    rng=None,
):
    """One ADR-018 datagram. Q is a small quadrature term, I carries amplitude."""
    rng = rng or random.Random(0)
    n_sub = len(amplitudes)
    payload = bytearray()
    for amp in amplitudes:
        i = int(round(amp))
        q = int(round(rng.gauss(0.0, 1.5)))
        payload += struct.pack("<bb", max(-127, min(127, i)), max(-127, min(127, q)))
    header = struct.pack(
        HEADER_FMT,
        MAGIC,
        node_id,
        1,
        n_sub,
        freq_mhz,
        seq,
        rssi,
        noise_floor,
        ppdu,
        flags,
    )
    return bytes(header) + bytes(payload)


def scenario_at(t, cycle=True):
    """Which scenario is running at time t (cycle alternates empty/walk)."""
    if not cycle:
        return None
    period = EMPTY_SECONDS + WALK_SECONDS
    phase = t % period
    return "walk" if phase >= EMPTY_SECONDS else "empty"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--host", default=DEFAULT_HOST, help="receiver address")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help="receiver UDP port")
    ap.add_argument("--node-id", type=int, default=1, help="first node id (default 1)")
    ap.add_argument("--nodes", type=int, default=1, help="how many nodes to emulate")
    ap.add_argument("--hz", type=float, default=20.0, help="frames per second per node")
    ap.add_argument("--seconds", type=float, default=0.0, help="0 = run until Ctrl-C")
    ap.add_argument("--n-sub", type=int, default=DEFAULT_N_SUB, help="subcarriers (64)")
    ap.add_argument(
        "--scenario",
        default="empty",
        choices=["empty", "walk", "cycle"],
        help="empty room, continuous motion, or 20s/12s cycle",
    )
    ap.add_argument("--seed", type=int, default=7, help="noise seed")
    args = ap.parse_args(argv)

    if not 1 <= args.node_id <= NODE_ID_MAX:
        print("error: --node-id must be 1..255", file=sys.stderr)
        return 2
    if args.nodes < 1 or args.node_id + args.nodes - 1 > NODE_ID_MAX:
        print("error: --nodes out of range for the given --node-id", file=sys.stderr)
        return 2
    if args.hz <= 0:
        print("error: --hz must be positive", file=sys.stderr)
        return 2
    if args.n_sub < 1 or args.n_sub > 4096:
        print("error: --n-sub must be 1..4096", file=sys.stderr)
        return 2

    rng = random.Random(args.seed)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    cycle = args.scenario == "cycle"
    node_ids = list(range(args.node_id, args.node_id + args.nodes))
    seq = {n: 0 for n in node_ids}
    period = 1.0 / args.hz
    start = time.monotonic()
    last_report = start
    sent = 0
    current = args.scenario if not cycle else "empty"

    print(
        "fake CSI node: %d node(s) -> %s:%d at %.0f Hz, %d subcarriers, "
        "scenario=%s%s"
        % (
            args.nodes,
            args.host,
            args.port,
            args.hz,
            args.n_sub,
            args.scenario,
            "" if not args.seconds else ", %.0fs" % args.seconds,
        ),
        file=sys.stderr,
        flush=True,
    )
    try:
        while True:
            now = time.monotonic()
            elapsed = now - start
            if args.seconds and elapsed >= args.seconds:
                break
            if cycle:
                current = scenario_at(elapsed)
            for node in node_ids:
                # per-node standing-wave phase so nodes are not identical
                amps = [
                    synthesize(k + node * 3, elapsed, current, rng)
                    for k in range(args.n_sub)
                ]
                sock.sendto(
                    encode_frame(node, amps, seq[node], rng=rng),
                    (args.host, args.port),
                )
                seq[node] += 1
                sent += 1
            if now - last_report >= 1.0:
                mean = sum(amps) / len(amps)
                print(
                    "  t=%5.1fs node=%d scenario=%-5s mean_amp=%5.1f frames=%d"
                    % (elapsed, node_ids[-1], current, mean, sent),
                    flush=True,
                )
                last_report = now
            sleep = period - (time.monotonic() - now)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)
    finally:
        sock.close()

    print("sent %d frames (%d node(s), %.0f Hz)" % (sent, args.nodes, args.hz))
    return 0


if __name__ == "__main__":
    sys.exit(main())
