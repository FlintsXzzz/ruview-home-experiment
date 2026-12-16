---
title: RuView Home Experiment Plan
tags: [ruview, esp32-s3, wifi-csi, experiment, home-assistant]
sourceRefs:
  - https://github.com/ruvnet/RuView
  - https://raw.githubusercontent.com/ruvnet/RuView/main/firmware/esp32-csi-node/README.md
  - https://raw.githubusercontent.com/ruvnet/RuView/main/docs/build-guide.md
  - https://raw.githubusercontent.com/ruvnet/RuView/main/docs/calibration-guide.md
lastReviewed: 2026-12-14
---

# RuView Home Experiment Plan

**Goal:** find out, in *your* room, whether RuView's coarse sensing
(presence/motion, maybe breathing) works well enough to keep — with real
measurements, not README numbers. Pose, heart-rate accuracy, sleep staging,
apnea, person-counting, and Matter are explicit **non-goals** (evidence in
the maintainer's deep-research report on RuView's claims, summarized in the
README's "What the research says" section).

**Proof stages used below** (per hardware-TDD discipline): `host` = laptop-only
simulation, `target` = one physical board observed, `system` = mesh + server +
room scenario. A stage never upgrades the one below it.

## Assumptions

- You have a 2.4 GHz-capable WiFi router/AP (the CSI source) and a laptop
  (or Pi) to run Docker — Docker 24+ recommended, 4 GB RAM min / 8 GB preferred.
- One room (~15–25 m²) for the first test, router in or adjacent to it.
- You don't own the boards yet (buy list below). If you already own
  ESP32-S3-DevKitC-1 8 MB boards, skip the purchase and start at Step 2.
- Ports are named per-OS below (`COM7` on Windows, `/dev/ttyUSB0` on Linux).

## Buy list (~$54, from the repo's own starter BOM)

| Item | Spec | Why this exact spec |
|---|---|---|
| 3× ESP32-S3-DevKitC-1 | 8 MB flash (docs also spec 8 MB PSRAM) | Compact S3-Zero/SuperMini boards overheat with modem-sleep off + DSP. Avoid N16R8 variants for now (open `sendto ENOMEM` issue #1764). |
| 3× USB-C data cables + 1× USB power adapter | — | Data cables, not charge-only, or flashing fails silently. |
| Existing router/AP + laptop/Pi | 2.4 GHz, not 802.11b-only rates | 802.11b DSSS/CCK replies carry no CSI. |
| *Optional* 4th board: ESP32-S3-DevKitC-1 | same as above | ESPectre control-arm node (Step 4b); keeps the RuView mesh unchanged; ~$10 |

Optional 4th node as a spare (one-change-at-a-time debugging is easier with a
known-good spare). **Do not buy ESP32-C6 for v1** — C6 firmware has open
CSI-stall/0-byte issues (#1941, #1384); S3 is the documented happy path.

## Step 0 — Host demo first ($0, proof stage: host)

Do this before parts arrive. It proves the server/dashboard path only.

```bash
docker pull ruvnet/wifi-densepose:latest
export RUVIEW_API_TOKEN=$(openssl rand -hex 32)   # required; container exits 64 without it
docker run -p 127.0.0.1:3000:3000 -e RUVIEW_API_TOKEN ruvnet/wifi-densepose@sha256:<digest-recorded-at-Step0-pull>
# → http://localhost:3000  (simulated data — expected, not a sensing result)
```

Also, in a clone: `python archive/v1/data/proof/verify.py` must print
`VERDICT: PASS` (deterministic pipeline replay; proves reproducibility, not
accuracy). Record the running image digest (`docker images --digests`) in the
evidence log — pin to it for the whole experiment so versions don't drift.

**Gate G0:** dashboard loads + verify PASS. If Docker won't run, stop here and
fix Docker; nothing downstream works without it.

## Step 1 — Flash ONE node (proof stage: target)

Use the **versioned release firmware bundle** (last stable:
`v0.8.8-esp32`), verify its checksums, and flash one board first. Do not build
from source for v1 (only reliable build = Docker `espressif/idf:v5.4`, and
source builds risk the 0-pps sdkconfig-overlay trap).

```bash
python -m esptool --chip esp32s3 --port <PORT> --baud 460800 \
  write_flash --flash_mode dio --flash_size 8MB \
  0x0 bootloader.bin 0x8000 partition-table.bin \
  0xf000 ota_data_initial.bin 0x20000 esp32-csi-node.bin

# password via file, never on the command line / in logs:
python firmware/esp32-csi-node/provision.py --port <PORT> \
  --ssid "YourWiFi" --password-file ~/.wifi-pass --target-ip 192.168.1.20
```

> **Physical gate:** On the named ESP32-S3-DevKitC-1 (record serial/port),
> powered over USB after flashing+provisioning, capture the node's CSI frame
> counter / pps log for 60 s. Expected: ~20 Hz per channel, sustained.
> Reply with the observed pps or `blocked: <reason>` — do not proceed on an
> unverified "it flashed".

**Troubleshooting branch (stop after 2 attempts on this gate, then reassess):**
0 pps → check you flashed the 8 MB bundle to an 8 MB board; low yield
(2–9/s self-ping, cf. #2287) → set the AP to 2.4 GHz with 802.11g/n rates
(not b), then retest with the traffic helper:
`python3 scripts/csi_poke.py 192.168.1.20 --hz 50 --seconds 60`.
Persistent `ENOMEM`/stalls → swap to the spare board (isolates board vs env).

Only when node 1 passes: flash nodes 2–3 the identical way, one at a time,
same gate each.

## Step 2 — Live server (proof stage: system)

Place nodes around the room edges with the router's waves crossing the room
center (sketch/photo the placement into evidence — placement *is* a variable).
Run the server in live mode:

```bash
docker run -p 127.0.0.1:3000:3000 -p <LAN_IP>:5005:5005/udp \
  -e RUVIEW_API_TOKEN -e RUVIEW_UDP_ALLOW=<node-ip-or-cidr> \
  -e CSI_SOURCE=esp32 ruvnet/wifi-densepose@sha256:<digest-recorded-at-Step0-pull>
```

Security notes: HTTP stays loopback-bound; UDP ingest is allowlist-only
(`--udp-allow`/CIDR equivalent). Do **not** use `RUVIEW_UDP_INSECURE_LAN=true`
except briefly on an isolated LAN. Remember CSI is through-wall sensing —
tell household members/guests it's running; it's privacy-friendlier than a
camera but it is still occupancy sensing.

## Step 3 — Calibrate (per docs/calibration-guide)

1. Empty room (no people, fans off), capture ≥600 frames (30 s @ 20 Hz —
   calibration fails below this).
2. Enroll: 8 anchors, ~4 min total (5×20 s + 3×30 s guided positions).
3. `train-room`.

Caveat from the docs: this loop was proven end-to-end only on synthetic CSI,
so your real run is itself an experiment result — log how far it gets.

## Step 4 — Measure (the actual experiment)

Thresholds below are **my proposed decision criteria**, not repo claims.
Record raw numbers regardless of pass/fail.

| Gate | Test | Pass criterion (proposed) | Known failure mode it probes |
|---|---|---|---|
| **G1 yield** | All nodes, 10 min steady | ≥15 Hz sustained, no stalls/ENOMEM | #1941/#1764/#1499-class firmware faults |
| **G2 presence** | (a) Empty room 10 min; (b) walk in/out ×10 | (a) "present" ≤20% of the time; (b) ≥9/10 detected (sustained ≥2 s ON in first 10 s), log latency each time; + 5-min stationary diagnostic trial (reported, not gated — heuristic is motion-based) | #2522 (99.6% present empty), #1440 (chance-level AUC) |
| **G3 breathing** | 1 still occupant, paced breathing (metronome app) 12/min then 18/min, 3 min each | MAE ≤2 brpm vs paced rate | Expect ~1.4–2.6 brpm from literature; single occupant + calibration quality gate required |
| G4 fall heuristic (optional, safe proxies only) | Sudden sit-down on couch / weighted-box drop, ×5 | Alert recorded or not; note latency | Threshold pipeline exists [heuristic]; accuracy unvalidated. **No real falls, ever.** |

Explicitly **not** gated (record if curious, expect garbage): heart rate,
pose skeleton, sleep stages, person count. Their repo status: HR heuristic
"Poor" per build guide, pose = stub, count = heuristic.

**Perturbation test (5 min, worth it):** with G2 passed, run a fan and a
microwave nearby — docs warn heuristics false-positive on both. Note what fires.

**Pre-register the protocol before you capture.** The evaluators score the
windows you hand them, so the windows must exist before the data does:

```bash
python3 scripts/segments.py --targets 12,18 --secs 180 --start now \
    --out segments.json --cues        # G3 schedule + operator cues
python3 scripts/trials.py --protocol walk10 --start now --out trials.json
python3 scripts/trials.py --perturb-out perturb.json --start now
```

With two or more boards, fuse before scoring —
`scripts/fuse.py --policy n-of-m --min-nodes 2 --report --empty A,B --trials trials.json`
— and keep the per-node rows in the same report: a fused pass next to every
single node failing is an aggregation artifact, not a sensor result. Capture an
empty-room baseline per room (`scripts/baseline.py capture`) and re-compare
before trusting a run against an older baseline; drift means G2's empty-room
percentage is no longer comparable across days.

## Step 4b — ESPectre control arm (run alongside G2)

Purpose: judge RuView presence **head-to-head** against a dataset-backed
baseline, not in isolation. [ESPectre](https://github.com/francescopace/espectre)
(GPL-3.0, ~10k★) is an ESP32 CSI motion sensor with ESPHome/MQTT/Matter support
and published datasets/weights/CI. It detects **motion** — by its own docs it
cannot identify people, count them, or prove a room empty — so compare
motion-event timelines, not occupancy claims.

Setup: flash the optional 4th ESP32-S3 with ESPectre's ESPHome firmware
following its repo docs; place it in the same room (edge/corner, waves crossing
the room center). NTP-sync the aggregator host so both systems' timestamps align.
Record ESPectre events via `scripts/mqtt_to_jsonl.py` (docs/espectre-control-arm.md)
to `.arduino/evidence/system/events-espectre.jsonl` — the evaluator consumes
JSONL `{"ts","state"}` only; raw HA/ESPHome logs must be converted first.

Protocol — mirror G2 exactly, changing one system at a time:
1. Empty room 10 min: log ESPectre motion events vs RuView "present" %.
2. Walk in/out ×10: log both timelines with aligned timestamps.
3. Fan/microwave perturbation (same 5 min as G2): note what each system fires on.

Interpretation:
- ESPectre clean + RuView noisy → RuView presence heuristics fail *in this room*
  (the #2522/#1440 failure mode made visible by a control).
- Both noisy → your RF environment is hostile (fans, multipath, AP rate config);
  fix the environment before judging either system.
- Both clean → presence/motion is genuinely working; RuView's value-add must
  then be proven at G3 (breathing), not assumed.

## Step 5 — Home Assistant (only after G1–G3)

MQTT broker (:1883) + sensing-server HA-DISCO publishing. Expect **15 announced
entities** (9 raw + 6 semantic, per the HA integration doc — not the README's
"21"). Vitals entities appear only after calibration passes its quality gate
with exactly one occupant. The `pose` entity will not appear (by design);
Matter is not runnable today — don't spend weekend hours on either.

## Decision tree at the end of the weekend

- **G1+G2 pass** → keep as a DIY presence sensor; extend to room 2, re-run G2
  per room (calibration is per-environment).
- **ESPectre control clean, RuView G2 fails** → your presence answer is ESPectre
  (motion); add Bermuda/mmWave if you need true occupancy. RuView stays for
  vitals/pose research only.
- **G1 fails after 2 bounded iterations** → stop. Document pps logs; the
  firmware path is the problem, not your room. Pivot: Espressif `esp-csi` for
  raw capture experiments.
- **G2 fails (empty-room false "present")** → this is the #2522 failure mode;
  RuView presence isn't usable in your space. Pivot for presence: mmWave
  (Seeed MR60BHA2 via ESPHome / Aqara FP2).
- **G3 fails** → treat vitals as decoration only. Same mmWave pivot actually
  measures breathing.
- **Everything marginal** → you've spent ~$54 to learn CSI hands-on; keep the
  nodes as generic ESP32s. No shame outcome.

## Evidence log

Append one line per action to `.arduino/experiment-log.jsonl` (schema seeded
in this workspace):
`{"ts","step","proof_stage","board","firmware","server_digest","action","observed","expected","verdict","artifact"}`.
No WiFi passwords, tokens, or IP-identifying data beyond your LAN's own notes
in the log. The `scripts/evidence_log.py` CLI validates schema/secret patterns
and appends entries; `scripts/evaluate_g2.py` / `evaluate_g3.py` score gates
G2 (incl. ESPectre control-arm comparison) and G3 against `config/gates.json`.
Their tests use synthetic fixtures only — evaluator proof, never sensor evidence.

## Rollback

Trivial by design: unplug nodes, `docker stop` the containers. Boards are new
(no prior firmware to preserve); if you later build from source, keep the
last-known-good release bundle + checksums before overwriting.

## Next action

See `.arduino/next-todo.md` — currently: DIY node-1 flash gate
(Step 0 host part done; Docker dashboard optional/blocked).
