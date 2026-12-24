# Wraith - no-hardware WiFi sensing

> Name note: unrelated to the WRAITH ESP32 radio-tomography preprint
> (Zenodo 24370428) - different project, same word.

Wraith is the no-hardware lane of this repo: it senses with the WiFi your
laptop already has, and it never pretends the radio can do more than it can.

- **RSSI tier - live everywhere.** Presence, motion energy, activity level,
  coarse left/center/right sector and an anomaly alarm, straight from the
  laptop's WiFi adapter (Windows Native Wifi, Linux `nmcli`/`iw`, macOS
  `airport`/`wdutil`/`system_profiler`, or a universal ping-jitter proxy).
- **CSI tier - only with genuine CSI.** When real Channel State Information
  arrives (from a supported laptop NIC, a recorded dataset, or another host on
  the LAN), Wraith runs a DensePose/RuView-inspired DSP layer: phase
  sanitization, conjugate ratio, subcarrier selection, spectrum, breathing-band
  estimate and Doppler profile. Without CSI the tier stays locked in the UI.

Zero runtime dependencies. Python 3.10+.

## Dashboard ([synthetic] demo)

![Wraith dashboard showing a [synthetic] CSI demo - scripted motion/breathing, not a real room measurement](assets/wraith-demo-synthetic.png)

*Screenshot captured locally from python -m wraith --simulate --csi-demo on 2026-12-24. The CSI panel is explicitly labelled [synthetic]; the RSSI side is simulated too. This proves the UI/pipeline renders, not sensing accuracy.*

## Run

```bash
python3 -m wraith                    # live from this laptop's WiFi
python3 -m wraith --simulate         # no radio: physics simulator
python3 -m wraith --doctor           # what this machine can sense
python3 -m wraith --headless --json  # one JSON object per tick
```

Dashboard: <http://localhost:8731>. Everything is local-only.

## Where CSI can come from with no extra hardware

CSI is a per-subcarrier view of the channel. Most laptop WiFi cards do not
expose it, and Windows/macOS drivers essentially never do. Honest options:

| Source | Hardware | Notes |
|---|---|---|
| Laptop NIC + [Nexmon CSI](https://github.com/seemoo-lab/nexmon_csi) | Broadcom chips (e.g. bcm43455c0 on a Raspberry Pi, bcm4339, bcm4358, bcm4366c0) | Linux/monitor mode; "no extra hardware" only if your machine has one of those chips. Wraith reads a saved pcap (`--csi-nexmon csi.pcap`) or a live pipe (`tcpdump -i wlan0 -w - | python3 -m wraith --csi-nexmon -`) |
| Intel 5300 CSI Tool / PicoScenes | Specific older Intel/Atheros NICs | Research drivers, Linux |
| Recorded CSI dataset or a file | none | `--csi-file PATH` replays what real hardware once recorded |
| Another host on the LAN | whatever it has | `--csi-udp PORT` accepts JSON CSI rows |

If your laptop cannot expose CSI, use the RSSI tier - it is the honest
capability of commodity WiFi. For *offline* analysis of genuine complex CSI
from a monostatic COTS laptop (no ESP32, no driver access required on your own
machine), `scripts/range_doppler.py` computes a range-Doppler power map and
motion ratio from a public 160 MHz recording; see `docs/datasets.md` for the
measured limitations. It is a research tool, not a calibrated presence gate.

## Real-data check (2026-12-23)

One CC-BY-4.0 Intel Wi-Fi CSI respiratory recording (Zenodo 20122379) was
imported with `scripts/datasets.py` (52 subcarriers, ~62 Hz, from `real-N`/
`imag-N` I/Q columns):

- importer: 2130 "sitting+walking" rows and 4480 "empty" rows, phase from
  `arg(H)`;
- `scripts/nyquist.py`: 62.5 Hz → Nyquist 31 Hz, so both the breathing and
  heart-rate bands are inside the limit;
- `scripts/csi_receiver.py --replay --calibration-secs 10`: the walking capture
  produced presence events, the empty one a single "absent" event;
- Wraith CSI analytics: steady-state motion 0.0136 (walk) vs 0.0095 (empty) -
  correct direction - but the peaks overlap (0.0146 vs 0.0225) and breathing
  confidence stays around 0.1 for both.

A third capture ("OneSitting") orders steady-state motion as expected - empty
0.0095 < sitting 0.0123 < sitting+walking 0.0136 - but the breathing estimate
returns the same ~6.6 bpm at ~0.1 confidence for empty and sitting, so it is
not credible on this data. The dataset provides no ground-truth breathing
rate, so further tuning would be unverifiable.

The real recording exposed three bugs that synthetic fixtures missed, now
fixed: a fixed sample-count window that was too short for the breathing band
at high rates, a mean-over-subcarriers motion metric that cancels
frequency-selective motion, and a phase term that measured static
inter-subcarrier spread instead of temporal change (plus a warm-up period so
the baseline settling is not scored). It remains a heuristic: one mixed clip
with no segment ground truth cannot validate breathing detection.



JSONL, one object per line (the schema `scripts/scope.py` and
`scripts/csi_receiver.py` already speak):

```json
{"ts": 1712345678.0, "node_id": 1, "amplitudes": [12.0, 13.5],
 "phases": [0.1, -0.2], "rssi": -57, "seq": 42}
```

`amplitudes` is required (>= 2 values). `phases`, `rssi`, `node_id`, `seq` are
optional and never invented when missing.

## Measured on this laptop (2026-12-24)

Host-side runs on Windows with the built-in WiFi adapter. They are
`[measured]` for radio and process behavior, but still `[heuristic]` for
accuracy - the detector is a motion heuristic.

- **G2 empty-room half.** A 10-minute run before the scan-cache fix showed
  **97.74% present** (FAIL; criterion <= 20%). An A/B run isolated the cause:
  all APs 95.8% vs the live connected AP alone 1.2%. After scan-cached
  neighbour APs were marked (they no longer drive room energy), the same
  10-minute run read **0.26% present -> PASS**.
- **60-minute soak.** 7,120 ticks, no crash, no stderr, memory flat at ~28 MB
  (no leak), 9.26% present in an uncontrolled room, 6-16 visible APs, one
  debounced anomaly, 2,993 logged samples and 8 transitions in SQLite.
  Reproduce with `scripts/soak.py`.
- **Not done:** the walk-in half of G2 (needs a person following the
  two-terminal protocol) and any paced-breathing G3 with real CSI.

## What the CSI layer does

1. **Phase sanitization** - unwrap, remove the linear slope across subcarriers
   (sampling-frequency / packet-detection delay) and the median offset (CFO).
2. **Conjugate ratio** - `H1 * conj(H2)` when two MIMO chains are captured in
   the same frame (e.g. Nexmon core/spatial rows sharing a timestamp): phases
   subtract, cancelling shared CFO/SFO and packet-detection delay. The circular
   temporal difference is exposed as `conj_phase_rms` / `conj_pairs` in the CSI
   snapshot and headless JSON as a **diagnostic only** - it does not drive
   presence or breathing, stays zero for single-chain streams, and is not
   validated as a detector.
3. **Hampel despike** - median/MAD outlier rejection.
4. **Subcarrier selection** - rank by motion/static variance ratio and keep the
   top-K most motion-sensitive subcarriers.
5. **Spectrum** - Goertzel power over a frequency grid; aggregate across
   subcarriers for a Doppler profile (a relative cue, not m/s).
6. **Band energies** - breathing 0.1-0.5 Hz, motion 0.5-4 Hz, both bounded by
   Nyquist.
7. **Breathing estimate** - breathing-band spectral peak with a peak-share
   confidence, suppressed while the body moves. Heuristic, not a medical
   measurement.

### What CSI here cannot do

One antenna has no bearing; range resolution is `c/2B` (7.5 m at 20 MHz).
Pose/skeleton, heart rate, identity, person counting and through-wall imaging
stay **locked** - the UI says so instead of drawing a fake body. Breathing is
near the noise floor and only reported with a confidence.

The `--csi-demo` source is **synthetic**: it proves the plumbing and the
graph, never the physics, and the UI badges it.

## The rest of the toolkit

| Flag | Effect |
|---|---|
| `--record PATH` / `--replay PATH` | capture a session to JSONL and replay it anywhere (no radio) |
| `--save-calibration` / `--load-calibration` | skip the 30 s quiet baseline on repeat runs |
| `--backend udp --udp-port 5005` | ingest external RSSI nodes as JSON datagrams |
| `--webhook URL` | POST transition/anomaly events to Home Assistant, n8n, ... |
| `--ignore-bssid` / `--only-connected` | filter noisy neighbour or virtual APs |
| `--interval`, `--calibrate` | sampling period and baseline seconds |

HTTP surface: `/` dashboard · `/api/state` · `/api/history` · `/api/stream`
(SSE) · `/api/export` (CSV/JSON) · `/metrics` (Prometheus).

## Measuring G2 in your room

The empty-room half already has a measured result on Windows: **0.26% present
over 10 minutes** after the scan-cache fix (criterion <= 20%). The walk-in half
is a two-terminal protocol:

```bash
python3 -m wraith --calibrate 20             # terminal 1: sensing + SQLite log
python3 scripts/marker.py trials.json enter  # terminal 2: walk in
python3 scripts/marker.py trials.json exit   # ... stay ~10 s, walk out (x10)
python3 scripts/g2_wraith.py --db wraith.db --trials trials.json
```

`g2_wraith.py` joins the logged state timeline with the pre-registered trials
and reuses the same evaluator as the CSI arm (`evaluate_g2.evaluate`), so both
arms are scored by identical code. `STILL` counts as present - a seated body
is occupancy, and the empty-room half must not be flattered. The empty window
defaults to the 10 minutes before the first walk-in (clamped to known data);
pass `--empty START,END` to be explicit. Record trials *before* scoring: the
marker file is append-only and prints its SHA-256 for the evidence log.

## Privacy

Nothing leaves the machine. The SQLite log stores signal statistics and state
only - never packet contents, never who is connected. Webhooks are the single
opt-in exception: only transition/anomaly events go to the exact URLs you set.
CSI sensing sees through walls: tell the household it is running.

## Tests

```bash
python3 -m unittest discover -s tests -p "test_wraith_*.py" -v
```

74 tests (plus the MQTT wire/bridge tests in `tests/test_mqtt.py`): capture
parsing (mocked OS calls), DSP/fusion/state, store, server
endpoints, CSI algorithms and sources. All synthetic - none of it is evidence
about a room.
