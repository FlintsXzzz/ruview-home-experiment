# FAQ

## Do I need Docker?

No — not for the DIY path. Docker was only for upstream's simulated-data
dashboard demo (Step 0). This host has no container runtime, so that
sub-check is logged blocked; the receiver + evaluators here are plain
Python 3.10+ stdlib. Install Docker only if you want upstream's dashboard.

## Receiver shows 0 fps. Now what?

In order: (1) node actually on the 2.4 GHz SSID and reachable at the
target IP you provisioned; (2) laptop firewall allows inbound UDP/5005
(Windows command in docs/diy-build.md); (3) AP mode is g/n, not
802.11b-only (b replies carry no CSI); (4) run
`scripts/csi_poke.py <NODE_IP> --hz 50 --seconds 60` to create traffic.
Still 0? Check the node serial log for "CSI streaming active" and the
target IP it prints — provisioning typos are the usual cause.

## Why does presence flicker present/absent at boundaries?

The heuristic is a threshold on amplitude delta; edges spike it.
Judge by fractions, not single events: `evaluate_g2.py` integrates
time-weighted percentages and the perturbation window exists exactly
to quantify this. `scripts/episodes.py --events events.jsonl --min-duration 5` hides
sub-5 s flicker when eyeballing timelines.

## Replay vs live — what's the difference?

`--replay amplitudes.jsonl` feeds recorded per-subcarrier amplitudes
through the same heuristic without UDP (learning-path Stage 2/3 work,
CI smoke tests). Live mode parses real ADR-018 frames from a flashed
node. Same heuristic, different evidence class: replay = [synthetic]
or [host], live node = [target]/[system] only with real captures.

## Can it detect who / how many / heart rate?

Not credibly today — that's the [measured] verdict of the research audits, not modesty. Person count in the
Tier-2 vitals packet is a slot heuristic; heart rate needs a phase
reference a single-antenna ESP32 doesn't have (field-wide finding);
identity is impossible from CSI presence events here. ESPectre control
arm faces the same limits (motion only). See docs/landscape.md tiers.

## Is this legal / okay for guests?

It's your own hardware on your own LAN observing RF disturbances in
your own home — the same class as a motion sensor, except through-wall.
Household opt-in and guest notice are project rules (docs/privacy.md).
Never point it at spaces you don't control, never expose the receiver
or any bridge to the internet.

## Where do I log results?

`scripts/evidence_log.py add` (validates + secret-scans), artifacts in
`.arduino/evidence/<stage>/`, gate issues via the template. Synthetic
output must never be logged as evidence — proof_stage honesty is the
whole point of the log.
