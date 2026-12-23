# Wraith

**No-hardware WiFi sensing for the home** - presence, motion and, when genuine CSI is available, breathing-band analysis from the WiFi your laptop already has. Wraith is the sensing app in this repo; the original RuView-CSI hardware experiment is preserved below as the optional hardware lane.

[![tests](https://github.com/FlintsXzzz/wraith-wifi-sensing/actions/workflows/tests.yml/badge.svg)](https://github.com/FlintsXzzz/wraith-wifi-sensing/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
[![Status: Step 0 done, hardware pending](https://img.shields.io/badge/status-Step%200%20done%2C%20hardware%20pending-orange.svg)](#status)

<img src="assets/social-preview.svg" alt="RuView Home Experiment — DIY ESP32 WiFi spatial sensing" width="720">

Does [RuView](https://github.com/ruvnet/RuView) WiFi-CSI sensing actually work
in a real home room? This repo is the experiment: BOM, flashing/calibration
protocol, measurement gates, and an evidence log — measured in one room,
against explicit pass criteria, instead of trusting README numbers.

Upstream project: https://github.com/ruvnet/RuView (MIT). This repo does not
fork it; RuView is used as-is (Docker image + versioned firmware bundles),
pinned by digest/checksum for reproducibility.

Upstream project: https://github.com/ruvnet/RuView (MIT). This repo does not
fork it; RuView is used as-is (Docker image + versioned firmware bundles),
pinned by digest/checksum for reproducibility.

## Wraith quickstart (no hardware)

```bash
python3 -m wraith                    # live from this laptop's WiFi (RSSI)
python3 -m wraith --simulate         # no radio: physics simulator
python3 -m wraith --csi-demo         # scripted CSI preview [synthetic]
python3 -m wraith --csi-file csi.jsonl --csi-follow   # genuine CSI rows
python3 -m wraith --doctor           # what this machine can sense
```

Dashboard at <http://localhost:8731>. Laptop WiFi gives RSSI everywhere;
the CSI tier (breathing band, spectrum, subcarrier selection) runs only on
genuine CSI - from a supported NIC, a recorded dataset, or another host via
`--csi-udp` - and stays locked otherwise. No ESP32 required.
Full guide: [docs/wraith.md](docs/wraith.md).

Host-side analysis toolkit (no radio needed):

```bash
python3 scripts/nyquist.py --fs 2.5 --config config/gates.json   # can this rate support the claim?
python3 scripts/datasets.py --input frames.npy --format npy --fs 100 \
    --dataset mm-fi --out frames.jsonl                            # public CSI -> replay rows
python3 scripts/evaluate_pose.py --pred pred.jsonl --gt gt.jsonl  # MPJPE / PA-MPJPE, benchmark-only
```

## Hardware lane: the RuView home experiment

The original experiment this repo was built around: does RuView WiFi-CSI
sensing actually work in a real room, measured against explicit gates? It
remains here, fully documented, as the optional hardware lane.

## Status

🧪 **Step 0 host part done; hardware pending.** Host evidence exists
(verify.py PASS, wheel smoke PASS — see [.arduino/evidence/host/](.arduino/evidence/host/));
the Docker dashboard check is blocked (no container runtime on the
host) and no physical-node evidence exists yet. Next: DIY node 1
([docs/diy-build.md](docs/diy-build.md), tracked in issue #2).

## The experiment in one screen

- **Hardware (~$54):** 3× ESP32-S3-DevKitC-1 (8 MB) + USB cables/adapter +
  existing 2.4 GHz router + laptop/Pi aggregator.
- **Pipeline:** ESP32-S3 CSI → UDP:5005 → RuView sensing server → dashboard /
  Home Assistant (MQTT).
- **Gates (proposed pass criteria, not vendor claims):**
  - G1 yield: ≥15 Hz CSI/node sustained 10 min, no stalls
  - G2 presence: empty room "present" ≤20% of 10 min; ≥9/10 walk-ins detected
  - G3 breathing: MAE ≤2 brpm vs metronome-paced breathing (12 and 18/min)
- **Spend path:** 1 node (~$10) → pass G1/G2 → scale to the full rig (~$54).
  Recommended buy: 2 boards ~$26–40 ([docs/budget.md](docs/budget.md)).
- **Control arm:** ESPectre (GPL-3.0, ESPHome-native) runs side-by-side in the
  same room during G2 — a dataset-backed motion baseline so RuView presence is
  judged head-to-head, not absolutely (see PLAN.md Step 4b).
- **Non-goals:** pose, heart-rate accuracy, sleep staging/apnea, person
  counting, Matter — the upstream repo's own docs label these experimental,
  first-cut, or stubbed (live pose model: 3.0% PCK@20, `confidence=0` runtime).

> **Privacy first:** CSI senses through walls — household opt-in and
> local-only processing are project rules. See [docs/privacy.md](docs/privacy.md).

## DIY ESP32 build (start here)

[`docs/diy-build.md`](docs/diy-build.md) is the end-to-end home build:
one ESP32-S3 node + your existing 2.4 GHz router → ADR-018 CSI over UDP →
`scripts/csi_receiver.py` presence events → `scripts/evaluate_g2.py` gate
scoring. Router prep (separate 2.4 GHz SSID, fixed channel 1/6/11, g/n
mode), flashing, poke/calibrate/walk-test steps, and troubleshooting.
Budget tiers (recommended ~$26–40 two-board buy): [`docs/budget.md`](docs/budget.md).

## Experiment harness (host-side, no hardware)

Core Python in `scripts/` is stdlib-only (one optional exception:
`mqtt_to_jsonl.py` needs `paho-mqtt`, see `requirements.txt`).
It scores the gates objectively once logs
exist; `tests/` covers the evaluator logic with synthetic fixtures
(arithmetic proof only — never evidence about a real sensor):

```bash
python3 -m unittest discover -s tests -v        # stdlib unittest suite, no dependencies
python3 scripts/evidence_log.py validate .arduino/experiment-log.jsonl
python3 scripts/evaluate_g1.py --log stats.jsonl   # receiver --stats-out, 10 min sustained
python3 scripts/evaluate_g2.py --ruview events-ruview.jsonl \
    [--espectre events-espectre.jsonl] --empty START,END --trials trials.json
python3 scripts/evaluate_g3.py --samples samples.jsonl --segments segments.json
```

Measurement inputs are **pre-registered before capture** — hand-picked
windows after seeing the data are how gates get gamed:

```bash
python3 scripts/segments.py --targets 12,18 --secs 180 --start now \
    --out segments.json --cues          # G3 breathing schedule + operator cues
python3 scripts/trials.py --protocol walk10 --start now --out trials.json
python3 scripts/trials.py --perturb-out perturb.json --start now  # fan/microwave
python3 scripts/fuse.py --events events-all.jsonl --policy n-of-m \
    --min-nodes 2 --report --empty START,END --trials trials.json
python3 scripts/baseline.py capture --frames dump.jsonl --empty START,END \
    --room living-room --out base.json   # then: compare base.json base2.json
python3 scripts/rssi_compare.py --frames dump.jsonl --empty START,END \
    --trials trials.json                 # RSSI vs CSI on identical rows
python3 scripts/scope.py --replay dump.jsonl   # loopback-only signal scope
```

Every one of these is a host-side tool over recorded data: they make a run
reproducible and its claims falsifiable, and none of them changes what a
gate means. The scope is a diagnostic oscilloscope — *"not body tracking"*
is printed on the page, because a moving graph is not evidence.

Thresholds live in `config/gates.json`. Pivot guidance per failed gate:
[`docs/alternatives-pivot-runbook.md`](docs/alternatives-pivot-runbook.md);
control-arm recording format: [`docs/espectre-control-arm.md`](docs/espectre-control-arm.md).

<details>
<summary>Evidence tiers &amp; research background (click to expand)</summary>

## Evidence tiers used here

Capability claims in this repo are tagged where load-bearing: **[measured]** real
hardware + artifact · **[heuristic]** DSP rule, accuracy unvalidated ·
**[benchmark]** public dataset, author-run · **[synthetic]** simulator
only · **[stub]** documented, not implemented. Vendor numbers are claims
until measured in your room (gates G1–G3). Full landscape, privacy rules
and learning path: [`docs/landscape.md`](docs/landscape.md) ·
[`docs/privacy.md`](docs/privacy.md) · [`docs/learning-path.md`](docs/learning-path.md).

## What the research says (2026-12-14)

A 4+3-lane primary-source audit of ruvnet/RuView found: coarse presence/motion
rests on real code and established WiFi-CSI science; the offline MM-Fi pose
benchmark (82.69% PCK@20) is author-run and unreproduced; no independent party
has reproduced any headline capability, and open upstream issues report
presence at chance under controls (#1440), a presence head that never outputs
"absent" (#1521), and 99.6% "present" in an empty room (#2522). Verdict:
**safe to experiment, unsafe to rely on.** This repo exists to test that
verdict in one real room.

Two 2026 peer-reviewed surveys back that verdict at literature scale: a
*Computer Communications* survey finds only a limited fraction of CSI papers
are potentially reproducible, and an *IEEE COMST* survey attributes
cross-room failures to domain shift. Standards status (802.11bf-2025,
802.11bi-2026) and why "spatial mapping" is out of scope by physics:
[docs/research/wifi-sensing-spatial-mapping-2026-12-15.md](docs/research/wifi-sensing-spatial-mapping-2026-12-15.md).

</details>

## Documentation

| Doc | Read when |
|---|---|
| [Wraith (no hardware)](docs/wraith.md) | Running WiFi sensing on your laptop |
| [Physics of sensing](docs/physics.md) | Wondering why a tier is locked |
| [Datasets & replay](docs/datasets.md) | Reusing public CSI without any hardware |
| [Research deep dive](docs/research/wifi-sensing-deep-dive-2026-12-23.md) | Checking the evidence behind a claim |
| [DIY build](docs/diy-build.md) | Building/flashing your first node |
| [Architecture](docs/architecture.md) | Understanding data flow & failure modes |
| [GitHub landscape](docs/research/github-wifi-sensing-landscape-2026-12-23.md) | Choosing tools from the ecosystem |
| [Bibliography](docs/research/bibliography.md) | Every paper the repo cites, resolved |
| [Landscape](docs/landscape.md) | Choosing between RuView and alternatives |
| [Privacy](docs/privacy.md) | Before running sensors in your home |
| [Learning path](docs/learning-path.md) | Learning CSI from the ground up |
| [FAQ](docs/faq.md) | Something doesn't work (0 fps, Docker, flicker) |
| [ESPectre control arm](docs/espectre-control-arm.md) | Running the Step 4b head-to-head |
| [Signal scope](docs/scope.md) | Watching CSI traces during calibration (diagnostic, not evidence) |
| [RavenScope + CSI](docs/integrations/ravenscope-csi.md) | Live radar UI fed by ESP32 CSI instead of laptop RSSI |
| [Pivot runbook](docs/alternatives-pivot-runbook.md) | A gate failed — what next |
| [Budget](docs/budget.md) | Ordering parts (recommended ~$26–40 buy) |
| [WiFi sensing research](docs/research/wifi-sensing-spatial-mapping-2026-12-15.md) | Judging a sensing/mapping claim, or why mapping is out of scope |

## Layout

- `wraith/` — the no-hardware sensing app (RSSI capture backends, DSP, CSI
  analytics, dashboard, SQLite, metrics/export/webhooks). `python3 -m wraith`.
- `PLAN.md` — the full weekend protocol: buy list, one-node-first flashing,
  calibration, G1–G4 measurements, Home Assistant step, decision tree
  (including when to pivot to mmWave presence/vitals sensors).
- `.arduino/` — maintainer loop state: goal/criteria, board profile, the
  single next action (`next-todo.md` — read first), append-only evidence
  log (proof stages host → target → system → deployment; nothing counted
  without an observation) and evidence artifacts per stage.
- `scripts/` — CSI receiver (+replay, Tier-2 vitals), UDP poke, MQTT→JSONL
  capture for the control arm, G1/G2/G3 gate evaluators, pre-registration
  helpers (`segments.py` for G3 pacing, `trials.py` for walk10/stationary/
  perturb windows), multi-node fusion (`fuse.py`), empty-room baseline drift
  (`baseline.py`), RSSI-vs-CSI A/B (`rssi_compare.py`), replay signal scope
  (`scope.py`), evidence-log validator, markdown link checker, synthetic
  smoke demo (`make smoke`).
- `config/gates.json` — gate thresholds (PLAN.md criteria, machine-readable).
- `tests/` — stdlib unittest suite over synthetic fixtures.
- `docs/` — DIY build guide; architecture; landscape matrix; privacy;
  learning path; FAQ; ESPectre control-arm checklist; pivot runbook; budget.
- `config/esphome-*.example.yaml` — Bermuda BLE-proxy and LD2410 mmWave
  ESPHome templates (pivot paths; verify against ESPHome docs).

## Safety & privacy notes

- CSI sensing sees through walls: household members are told it's running.
- Server HTTP binds loopback only; UDP ingest is allowlist-only; the API
  token is generated locally and never committed (see `.gitignore`).
- WiFi passwords go in a local password-file, never in this repo.
- Not a medical or safety device. No real fall tests.
