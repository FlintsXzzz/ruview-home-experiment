# DIY build: ESP32 WiFi spatial sensing on your home router

The minimal real system: **one ESP32-S3 node** sniffs Channel State
Information (CSI) from your existing 2.4 GHz home router and streams it to
your laptop, which turns it into presence/motion events. No new router, no
cloud, no cameras. Everything below is verified against the upstream
firmware docs (ADR-018) and this repo's scripts; hardware steps are yours
to run at the physical gates.

```
Your router (2.4 GHz AP) ──waves──▶ room/people ──scatter──▶ ESP32-S3 node
ESP32 ──UDP ADR-018 frames :5005──▶ laptop: scripts/csi_receiver.py
                                  └─▶ events.jsonl ─▶ scripts/evaluate_g2.py
```

## Hardware (1 node first, ~$10)

- ESP32-S3-DevKitC-1, **8 MB flash** (full-size board). Avoid compact
  S3-Zero/SuperMini boards — docs warn they overheat with modem-sleep off.
- USB-C **data** cable (charge-only cables fail flashing silently).
- Your existing router + a laptop/Pi as aggregator. That's it.

## Router prep (5 minutes, the part people skip)

CSI quality is decided here:

1. Enable a **separate 2.4 GHz SSID** if your router band-steers; the node
   must land on 2.4 GHz, not 5 GHz.
2. Fixed channel **1, 6, or 11** (no auto-hop), 20 MHz width if selectable.
3. Mode **802.11g/n** — pure 802.11b (DSSS/CCK) replies carry **no CSI**.
4. WPA2 security. Note the password; provisioning uses a password *file*,
   never the command line / git.

## Flash the node (RuView firmware, prebuilt bundle)

Use the versioned release bundle (last stable `v0.8.8-esp32`), verify its
checksum manifest, then (PLAN.md Step 1):

```bash
python -m esptool --chip esp32s3 --port <PORT> --baud 460800 \
  write_flash --flash_mode dio --flash_size 8MB \
  0x0 bootloader.bin 0x8000 partition-table.bin \
  0xf000 ota_data_initial.bin 0x20000 esp32-csi-node.bin

python firmware/esp32-csi-node/provision.py --port <PORT> \
  --ssid "Your2.4GHzSSID" --password-file ~/.wifi-pass \
  --target-ip <LAPTOP_IP_ON_YOUR_LAN>
```

(Paths per upstream repo layout; clone upstream or copy the bundle +
`provision.py` locally. Building from source needs ESP-IDF v5.4 via Docker
— the only reliable cross-platform build per upstream docs.)

Alternatives on the same board: **ESPectre** ESPHome firmware (motion →
Home Assistant, see docs/espectre-control-arm.md) — pick one firmware per
board; don't mix on the same node during an experiment.

## Run the receiver (laptop)

```bash
# 1) Receiver (calibration = empty room, default 60 s)
python3 scripts/csi_receiver.py --bind 0.0.0.0 --port 5005 \
    --calibration-secs 60 --out events.jsonl --vitals-out vitals.jsonl

# 2) From a second terminal/shell: stimulate traffic so the AP talks
#    to the node often enough to yield ~20 CSI frames/s
python3 scripts/csi_poke.py <NODE_IP> --hz 50 --seconds 60

# 3) Walk test: empty room (calibrating) -> enter -> walk -> sit 30 s -> leave
```

Frame format: ADR-018, magic `0xC5110001`, 20-byte header (node id,
antennas, subcarriers, freq, seq, RSSI…), signed-byte I/Q pairs.
The receiver validates magic, counts frames/bad packets to stderr every
10 s (watch the fps), and emits `{"ts", "state", "node_id"}` JSONL on
state changes. Presence = adaptive amplitude-delta heuristic (upstream
Tier-2 class): expect possible edge flicker and fan/microwave false
positives — that's what gate G2 measurement is for. `--vitals-out` additionally
records the node's own 1 Hz Tier-2 vitals packets (presence/motion/fall
flags, breathing/HR estimates, person count) — edge heuristics [heuristic], logged
for cross-checking against the receiver's own events, never as ground
truth.

Windows firewall (if receiver sees nothing):

```bat
netsh advfirewall firewall add rule name="ESP32 CSI" dir=in action=allow protocol=UDP localport=5005
```

## Score it (gate G2)

```bash
python3 scripts/evaluate_g2.py --ruview events.jsonl \
    --empty START,END --trials trials.json [--perturb START,END] \
    --config config/gates.json --out g2-result.json
```

Empty-room window = your empty 10 min; trials = walk in/out timestamps.
Pass = false-present ≤20% and ≥90% walk-ins detected (config/gates.json).
`--perturb START,END` (evaluate_g2.py) additionally scores your fan/microwave
window as a diagnostic percentage — not gated, but recorded. Write
enter/exit trials beforehand with `scripts/marker.py` on the aggregator
clock and cite its sha256 in your evidence entry.

## Scale out (optional, after 1 node passes G1/G2)

- Add nodes 2–3 (`node_id` differs, same aggregator UDP/5005). Receiver
  keeps per-node calibration automatically.
- Multi-node placement: room edges, router waves crossing the center.
- Home Assistant: this receiver is JSONL-only by design (v1). For HA,
  use RuView's sensing server (MQTT) or ESPectre-on-ESPHome instead —
  don't bolt MQTT onto the heuristic without a G2 pass first.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| 0 fps in receiver stats | Firewall / wrong target IP / node on 5 GHz | netsh rule above; check node IP; separate 2.4 GHz SSID |
| ~1–9 fps | Quiet AP, low TX rate | `csi_poke.py` at the node/AP client; AP mode g/n not b |
| Frames but always "present" | Calibration done with motion/fan on | Recalibrate truly empty, fans off, 60 s |
| Flickery present/absent | Heuristic edge effect | Judge by G2 fraction (evaluator), not single events |
| Node hot / resets | Compact board thermals | Full-size DevKitC-1; USB power, ventilated spot |

## Safety & privacy

CSI senses through walls — tell household members/guests it's running.
Keep the aggregator on your LAN, UDP allowlist where your router allows,
tokens/passwords out of git (see `.gitignore`). Not a medical or safety
device; no real fall tests.
