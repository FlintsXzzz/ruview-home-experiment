# RavenScope + ESP32 CSI: the modified-frontend path

RavenScope is a zero-dependency WiFi radar that reads **RSSI** from your
laptop's existing connection — one number per AP, ~1 Hz, and it says so
(breathing/HR/pose are explicitly *locked*). The Action Lab video
("Seeing Through Walls Using Nothing but Wi-Fi") swapped that input for
ESP32 **CSI** frames and added a live graph and a full-screen view.

This doc is the version of that build that keeps the evidence honest:
the firmware needs **no modification** at all, the backend is a 4-file
drop-in, the "live graph" is our already-disclaimed scope, and every
claim here is `[synthetic]` or `[heuristic]` until real boards run.

> Evidence tiers: `[measured]` real hardware + artifact · `[heuristic]`
> DSP rule, unvalidated · `[benchmark]` public dataset, author-run ·
> `[synthetic]` simulator only · `[stub]` documented, not implemented.
> Everything on this page is **`[synthetic]`** except where it quotes
> upstream documentation.

## TL;DR

| Question | Answer |
|---|---|
| Do I have to modify the firmware? | **No.** Creds, target IP, node id and port are NVS, written by `provision.py` — no reflash, no patch. |
| Which build for an ESP32-S3-DevKitC-1? | The `sdkconfig.defaults.devkitc` overlay (or the 4 MB headless release bundle). The *default* build compiles display support in; the runtime panel probe false-positives on a board with no panel, which disables the CSI upgrade and **collapses yield to 0 pps**. |
| Can I build it here? | Not in this container — no container runtime, and the firmware builds through the `espressif/idf:v5.4` image. Build elsewhere, or use the release bundle, or run the QEMU mock image. |
| What does the frontend gain? | A sixth capture backend (`--backend csi`): 64 subcarrier amplitudes at ~20 Hz per node instead of one RSSI at ~1 Hz. |
| What does it *not* gain? | Range, bearing, breathing, heart rate, pose. Amplitude cannot produce them — see [the physics ceiling](#what-csi-amplitude-cannot-give-you). |

## Data path

```
ESP32-S3 node(s)  --UDP:5005, ADR-018 binary-->  RavenScope csi backend
                                                    |  amplitudes -> dB
                                                    |  one Sample / tick
                                                    v
                        RavenScope DSP (Hampel -> EMA baseline -> residual RMS
                                       -> energy vs calibrated noise floor)
                                                    |
                            +-----------------------+-----------------------+
                            |                                               |
                    dashboard :8731                             --csi-record PATH
                    (state, energy, links)                              |
                                                                scope.py --follow
                                                                (signal traces :8765)
```

Only one process owns UDP:5005. `--csi-record` tees frames to JSONL in
exactly the schema `scripts/scope.py` already reads, so the scope follows a
file and never fights the backend for the socket.

## The patch surface

Four files, roughly 60 lines net. `integrations/ravenscope/apply.py` applies
them, anchored on exact source text, idempotent, and exits 3 rather than
guessing if the anchors are gone (a different RavenScope version).

| File | Change | Why |
|---|---|---|
| `ravenscope/capture/csi_udp.py` | **new** backend | The video's core change: decode ADR-018, emit `Sample` |
| `capture/__init__.py` | import, `__all__`, `select_backend` branch | `--backend csi` resolves like every other backend |
| `cli.py` | `csi` choice, `--csi-bind/--csi-port/--csi-nodes/--csi-granularity/--csi-record`, constructor, honest RuView note | the flags the video's fork added, minus the UI surgery |
| `engine.py` | honour `backend.sectors = False` | see [sectors](#why-the-sectors-panel-is-switched-off) |

RavenScope's `capture/ruview_csi.py` is a **probe only** — it imports the
`ruview` wheel to list extractor classes and never accepts a frame. That is
the gap the video filled, and the reason a capture backend is the right
seam rather than a new app.

## Why amplitudes are converted to dB

RavenScope's DSP is written for RSSI: despike, subtract a slow EMA baseline,
take the residual RMS, and scale it against a calibrated noise floor

```
energy = 1 - exp(-excess / (1.5 * floor)),   excess = max(0, rms - floor)
```

with `floor = max(noise_floor, 0.3)`. Feed it raw CSI amplitudes (0..181)
and every frame is "saturated motion"; feed it `20*log10(max(amp, 1))`
(~0..45 dB) and the residual statistics land in the same regime a real RSSI
trace does. This is one line of the backend and it is the difference between
a useful graph and a permanently red one. `[heuristic]` — the mapping is
argument, not calibration; a board run should confirm the residual spread.

## Granularity: one link per node, or one per subcarrier

| Mode | Links (3 nodes × 64 sc) | Sees | Cost |
|---|---|---|---|
| `node` (default) | 3 | mean subcarrier dB — the aggregate path change | cleanest, physically one RF link per node |
| `subcarrier` | 192 | frequency-selective fading across the band | more sensitive, much noisier, 192 DSP states |

A finding from building the synthetic node worth keeping: **a
phase-rotated ripple across subcarriers cancels in the node mean**. When the
demo modulator rotated each subcarrier's phase, the mean sat at zero energy
throughout a "walk"; when it moved them in phase (all-positive shape), the
mean tracked it. So `node` granularity is a low-pass filter over
subcarriers, and subcarrier-selective motion — the thing CSI is actually
better at — is exactly what it attenuates. If a real node shows motion the
node mean misses, try `--csi-granularity subcarrier` before concluding the
hardware is fine. `[synthetic]`

## Why the sectors panel is switched off

RavenScope infers left/center/right by splitting its link list into three
contiguous groups. With three APs that is a coarse but real bearing. With
CSI links the groups are *nodes* or *subcarrier indices* — no geometric
meaning at all. The backend sets `sectors = False` and the engine patch
reports no sector instead of inventing one. A confident "center" label from
subcarrier order would be fabricated geometry, which is the exact failure
mode this repo exists to avoid.

## The live signal graph

```
python3 scripts/scope.py --follow /tmp/csi-live.jsonl
```

`--follow` tails a growing file: it joins at end-of-file, holds back
incomplete trailing lines, drops malformed rows instead of dying, and
reopens from the start if the file is truncated. Reusing the scope also
reuses its disclaimer (`Signal display — not body tracking. No pose, no
identity, no image.`) and its loopback-by-default binding — a moving graph
is still not evidence.

## Full-screen display

No code: any browser can full-screen the dashboard.

- Chrome/Chromium: `chromium --kiosk --app=http://127.0.0.1:8731/`
- Firefox: `F11`, or `--kiosk`
- RavenScope `--no-browser` starts the server without opening a tab; the
  scope prints its URL to stderr for the same purpose.

Keep the bind on loopback unless the room is on a trusted LAN — poses and
presence have no auth in either UI.

## Firmware truth (`ruvnet/RuView`, `firmware/esp32-csi-node/`)

**No source modification is required.** The video says "lightly modified
firmware"; the upstream tree already exposes everything that fork changed as
runtime configuration.

| Setting | Where it lives | How to set it |
|---|---|---|
| WiFi SSID/password | NVS | `python3 firmware/esp32-csi-node/provision.py --port COM7 --ssid "X" --password-file ~/.wifi-pass` (`chmod 600`) |
| Receiver IP / port | NVS (`target_ip` 192.168.1.100, `target_port` 5005) | `provision.py --target-ip 192.168.1.20` |
| Node id | NVS (`node_id`) | `provision.py`, or `config_push.py --node <ip> --set node_id=2` |
| Edge tier | NVS (`edge_tier`: 0 raw / 1 basic DSP / 2 full) | `config_push.py` over HTTP :8032 (Bearer OTA PSK) |
| LED | NVS (`led_mode` 0 off / 1 steady / 2 flicker 40 Hz) | set `led_mode=off` for a bedroom; 40 Hz flicker is the default |
| Channel hopping | NVS (`hop_count`, `chan_list`, `dwell_ms`) | remote set goes through trial/rollback — these are risky params |

Build (needs Docker or ESP-IDF v5.4 locally):

```
docker run --rm -v "$(pwd)/firmware/esp32-csi-node:/project" -w /project \
  espressif/idf:v5.4 bash -c "rm -rf build sdkconfig && \
  cat sdkconfig.defaults.devkitc >> sdkconfig.defaults && \
  idf.py set-target esp32s3 && idf.py build"
```

Flash offsets (from the release bundle's `SHA256SUMS.txt`-verified layout):
bootloader `0x0`, partition table `0x8000`, otadata `0xf000`, app `0x20000`,
`--flash_size 8MB --flash_mode dio`.

Success looks like one log line:

```
CSI streaming active -> 192.168.1.20:5005 (edge_tier=2, OTA=ready, WASM=ready)
```

### When G1 yield is low

If the gateway answers ICMP in 802.11b DSSS/CCK there is **no CSI** for that
frame, so 15 Hz can miss while the link looks healthy. Upstream ships

```
python3 scripts/csi-udp-poke.py <node-ip> --hz 50 --seconds 60
```

run from a **wired** LAN host: it forces HT traffic so the node sees
HT-LTF preamble. G1 is a yield gate (`≥15 Hz/node, 10 min, no stalls`), so
this belongs in the capture procedure, not in the frontend.

### No hardware at all

The firmware has a QEMU lane (`sdkconfig.qemu`, `CONFIG_CSI_MOCK_ENABLED=y`)
with ~10 canned scenarios (empty room, walking, fall) at 20 Hz over slirp.
It needs Espressif's QEMU fork built from source; it produces *plausible
frames*, so it exercises this whole chain but proves nothing about a room.

## What CSI amplitude cannot give you

Range resolution is `c/2B`: **7.5 m at 20 MHz**, 3.75 m at 40, 1.88 m at 80,
0.94 m at 160. One antenna has no angle; aperture is what buys bearing
(`sin θ ≈ λ/d`, λ = 12.5 cm at 2.4 GHz). Phase is fragile on this hardware
(CFO/SFO/AGC drift), which is why upstream added gain lock and baseline
normalisation before any phase-based feature works.

So: **motion energy, presence, and coarse through-wall sensitivity** are what
this path can support. Breathing is near the noise floor; HR, pose,
identity and imaging are out of reach here and stay locked in the UI. The
`docs/scope.md` position is unchanged: the scope shows signals, the gates
score evidence.

## Verify without hardware

Two commands, no board, no camera, nothing recorded:

```
# terminal 1 - the frontend, listening for ADR-018 frames
cd <raven-scope> && python3 -m ravenscope --backend csi --calibrate 8 \
    --interval 0.2 --csi-record /tmp/csi-live.jsonl

# terminal 2 - a synthetic node: 20 s empty, 12 s walk, repeat
python3 scripts/fake_csi_node.py --scenario cycle --seconds 60 --hz 20

# terminal 3 - the live signal graph
python3 scripts/scope.py --follow /tmp/csi-live.jsonl
```

Measured on 2026-12-15 in this checkout `[synthetic]`:

- 799 frames at 20 Hz reached the backend; `--csi-record` wrote a file
  `scope.load_replay` accepts (773 rows tailed live, 64 amplitudes each).
- With `--calibrate 8`, the headless state line went
  `EMPTY → STILL → MOTION → STILL` as the synthetic walk started and stopped,
  peak energy 0.39 against a 0.28 `motion_enter` threshold.
- With a 0.4 s calibration the same walk peaked at 0.24 — below
  `motion_enter`. Calibration length moves the noise floor, so a short
  calibration makes the frontend look deaf. Calibrate in the empty room.

What this proves: the wire format, the dB mapping, the DSP plumbing, the
JSONL contract, and the state machine wire together. What it does **not**
prove: anything about a room, a person, or a board.

## Honesty checklist for this integration

- [x] No firmware patch presented as necessary — NVS covers config
- [x] Amplitude → dB documented as a heuristic mapping, not calibration
- [x] No sector/bearing emitted when the geometry does not exist
- [x] Breathing/HR/pose left locked; no field invented to fill the UI
- [x] Demo labelled `[synthetic]` in code, docs and test names
- [x] One UDP owner; the scope follows a file instead of a socket
- [x] Loopback-by-default preserved in the new code path
