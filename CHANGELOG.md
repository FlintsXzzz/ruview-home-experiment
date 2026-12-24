# Changelog

All notable changes to this project are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added (Wallhack1.8k ESP32 CSI benchmark, 2026-12-24)
- `scripts/benchmark_esp32_csi_presence.py`: streams ESP32-CSI-Tool CSV
  (`csi_data` interleaved I/Q) through production `CsiAnalyzer.motion` and
  reports per-case distributions (benchmark tier). Synthetic tests.
- Real-data result (Wallhack1.8k, Zenodo 8188999, CC-BY-4.0, 100 Hz,
  8000-packet slices): LOS/BQ empty median 0.1955 (p95 0.6546) vs walking
  0.6238 (3.191x) / walking+arm 0.6523 (3.337x). NLOS/BQ empty 0.0672
  (p95 0.1971) vs walking 0.4000 (5.952x) / walking+arm 0.3401 (5.061x).
  LOS/PIFA empty median 0.2067 (p95 0.5074) vs walking 0.1315 (ratio 0.252);
  NLOS/PIFA empty median 0.094 (p95 0.2329) vs walking 0.3807 (ratio 4.05).
  Conservative gate `empty p95 < motion p25` **FAIL** in all four slices
  (LOS/BQ, NLOS/BQ, LOS/PIFA, NLOS/PIFA). Empty baselines differ by antenna
  type; some ratios show motion *below* the empty median. Honest mixed
  evidence; documented in `docs/datasets.md`.
- Fix: handle Wallhack-style `data` column + negative `local_timestamp`.

### Added (CSI presence benchmark, 2026-12-24)
- `scripts/benchmark_csi_presence.py`: scores Wraith's production
  `CsiAnalyzer.motion` on labelled empty vs motion CSI JSONL recordings and
  reports distribution/separation (benchmark tier, not live-room evidence).
  Supports multiple `--motion/--label` cases against one baseline.
- Real-data result (Zenodo 20122379, 20 MHz Intel CSI, 52 sc, ~62 Hz): empty
  median 0.0105 (p95 0.0165, n=4477) vs 5 non-empty conditions
  (sitting+walking 1.019, sitting-only 1.105, sitting+computer 1.086,
  sitting+walking-WiSENSE26 1.105, sitting+computer-WiSENSE26 1.152) ->
  **all FAIL** separation (`empty p95 < motion p25`). Honest negative
  benchmark; documented in `docs/datasets.md`.

### Added (synthetic dashboard screenshot, 2026-12-24)
- docs/assets/wraith-demo-synthetic.png: viewport capture of the local
  [synthetic] CSI demo, labelled as scripted/non-real in docs/wraith.md.
- Dashboard shows the conjugate two-antenna diagnostic in the CSI note when
  conj_pairs > 0 (diagnostic only; no presence/breathing claim).

### Added (G3 paced-breathing benchmark, 2026-12-24)
- `scripts/g3_breathing.py`: scores Wraith's production breathing estimator
  against the public paced-breathing CSI dataset
  (`AlbanyArmenta0711/WiFi-CSI-MiningTool`, GPLv3, 17 subjects x
  9/12/15/18/21 BPM) using `config/gates.json`. Reports locked/total window
  coverage alongside MAE. 5 tests with synthetic fixtures.
- `docs/datasets.md` records the full 17-subject result: **85 files, 1,183/1,190
  locked windows, MAE 2.341 BPM -> FAIL** (gate <= 2.0). Median estimate is
  exact at every paced rate, but per-window variance is too high. A
  subject-held-out confidence threshold (S1-S8 pick, S9-S17 held out) cuts MAE
  to 0.502 on held-out data but only locks 33% of windows - reported as a
  confidence-coverage tradeoff, not a G3 pass.

### Fixed (dashboard copy, 2026-12-24)
- The dashboard's locked-CSI note no longer implies an ESP32 is the only way
  in: it lists `--csi-nexmon` (supported laptop NIC), `--csi-file` and
  `--csi-udp`, matching `docs/wraith.md`.

### Added (RF-DS replication, 2026-12-24)
- `wraith/rfds.py`: pure-Python replication of the Range-Filtered Doppler
  Spectrum method (Sanson et al., PerCom 2026 WiSense, arXiv:2603.10845):
  cosine-windowed high-pass MTI FIR, frequency-domain range-gate matched
  filter, clipped adaptive noise floor, detection-window averaging and
  majority voting.
- `scripts/rfds.py`: offline evaluator with ground-truth label aggregation.
- `docs/datasets.md` and `docs/research/bibliography.md` record the paper and
  the measured replication on the public monostatic-laptop dataset: **it does
  not reproduce the paper's accuracy** (near-vs-far 0.459, far zones/out 0%
  present but zone 1 only 30.2% present). Honest negative result; not wired
  into Wraith's live presence decision. 6 new tests.

### Added (range-Doppler + I/Q suffix importer, 2026-12-24)
- `wraith/range_doppler.py`: pure-Python radix-2 FFT, median static-background
  cancellation, inverse-FFT delay profile (`c/2B`) and Hann-windowed Doppler
  FFT per range bin. Exposes `motion_ratio` as a relative research cue.
- `scripts/range_doppler.py`: offline CLI over canonical CSI JSONL with
  optional ground-truth label aggregation.
- `scripts/datasets.py` now parses suffix-style I/Q columns
  (`csi1-0-real`/`csi1-0-imag`, Nexmon/csiread exports) and has a
  `monostatic-laptop` provenance recipe.
- `docs/datasets.md` records measured checks on two public CSI datasets:
  amplitude-only CV fails on monostatic laptop CSI, and the range-Doppler
  prototype separates macro motion in median with overlapping distributions
  (not a calibrated gate). 10 new tests.

### Added (two-antenna conjugate diagnostic, 2026-12-24)
- `conjugate_ratio` is now wired into `CsiAnalyzer`: when two MIMO chains
  share a timestamp and subcarrier count, `H1 * conj(H2)` cancels shared
  CFO/SFO and the circular phase delta is reported as `conj_phase_rms` and
  `conj_pairs` in the CSI snapshot / headless JSON. Diagnostic only; single-
  chain streams report zero. Three new tests, including a CFO-cancellation
  check.

### Added (measured results + soak runner, 2026-12-24)
- `scripts/soak.py`: runs any command for a fixed time while sampling its
  resident memory (psapi on Windows, `/proc` on Linux, `ps` on macOS), then
  reports min/max/first/last/growth. Terminating a long-running monitor at the
  deadline counts as success; a crash before it does not.
- `tests/test_soak.py` (5 tests, short synthetic runs).
- `docs/wraith.md` now records the measured host-side results: G2 empty-room
  97.74% -> **0.26% PASS** after the scan-cache fix, and the 60-minute soak
  (no leak, ~28 MB flat).
- `docs/landscape.md` adds the Wraith row to the comparison matrix.

## [0.4.0] - 2026-12-24

### Added (G2 scorer for Wraith, 2026-12-24)- `scripts/g2_wraith.py`: joins a Wraith SQLite/JSONL state timeline with
  pre-registered marker trials and scores G2 through the same
  `evaluate_g2.evaluate` the CSI arm uses. `STILL` counts as present; the auto
  empty window is clamped to covered data so an uncovered window reports
  unknown instead of absent.
- `tests/test_g2_wraith.py` (9 tests over synthetic timelines).
- `docs/wraith.md`: the two-terminal G2 protocol.

### Changed (Wraith polish, 2026-12-24)
- `--headless --json` now includes a trimmed `csi` object when the CSI tier is
  active (it was silently omitted before).
- Link rows carry `cached`; the dashboard marks scan-cached neighbour APs with
  a `scan` tag and a tooltip explaining they drive direction, not room energy.
- `--csi-nexmon -` reads a live pcap stream, so `tcpdump -i wlan0 -w -` can be
  piped straight into Wraith on a NIC Nexmon supports.
- CLI tests cover the Nexmon flags; the Nexmon source is tested with an
  in-memory stream.
- The MQTT client reconnects automatically (rate-limited), so a broker restart
  no longer silently drops every later message.
- The Windows `netsh` fallback now has an end-to-end sample test, and the FAQ
  answers the common Wraith questions (locked CSI, false ACTIVE, dataset replay).

### Fixed (scan-cached neighbour APs)
- Neighbour access points whose RSSI comes from the OS scan cache (Windows
  BSS list, macOS neighbour scan, `nmcli` scanned rows) are now marked as
  cached and cannot drive room-energy fusion; live links always win, and
  cached links still contribute to direction. **Measured on real hardware:**
  the empty-room "present" rate on Windows fell from **95.8% to 1.2%** after
  the fix (G2 criterion ≤ 20%), matching the live-connected-AP baseline.
- `Sample.cached` / `LinkStats.cached`, preserved by the universal filters;
  fusion tests for cached-vs-live and cached-only cases.

### Added (verified bibliography, 2026-12-23)
- `scripts/bibliography.py`: scans the repo for arXiv/DOI links, resolves them
  against the public arXiv and Crossref APIs and writes
  `docs/research/bibliography.md` plus a machine-readable `.jsonl`. Full texts
  are never downloaded or vendored - metadata and links only, so every paper's
  license is respected.
- `tests/test_bibliography.py` (7 tests over fixture payloads and a temp tree).
- First run: 18 references, 17 resolved with exact titles/authors/venues; the
  one unresolved DOI keeps its link and a ⚠ marker rather than a guessed title.

### Added (Nexmon pcap CSI + GitHub landscape, 2026-12-23)
- `wraith/capture/nexmon.py` + `--csi-nexmon`/`--nexmon-chip`: read genuine
  CSI from Nexmon classic-pcap captures (Ethernet, int16 chips such as
  bcm4339/bcm43455c0). This is the real "CSI from a laptop NIC, no ESP32"
  path; float-encoded chips are rejected instead of guessed. Format verified
  against the MIT csiread implementation and reimplemented independently.
- `tests/test_nexmon.py` (6 tests, hand-built pcap fixtures: int16 pairs,
  metadata, endianness, nanosecond timestamps, pcapng/radiotap/float-chip
  rejection, truncation).
- `docs/research/github-wifi-sensing-landscape-2026-12-23.md`: universal
  star-sorted GitHub survey of the WiFi-sensing ecosystem, with a compact
  prior-art matrix (also on the Pages site).
- `docs/learning-path.md`: a no-hardware branch (Nexmon/Intel 5300/Atheros,
  dataset replay, Wraith) for readers with no node.
- The Pages site no longer hardcodes a test count (it drifted twice).

### Added (integrations & tooling, 2026-12-23)
- `wraith/mqtt.py`: dependency-free MQTT 3.1.1 publisher and Home Assistant
  discovery bridge (`--mqtt-host`, `--mqtt-user`, `--mqtt-password-file` or
  `WRAITH_MQTT_PASSWORD`). QoS 0 only; state is throttled to 1 Hz and trimmed,
  events are forwarded immediately. Credentials never appear on the command
  line.
- `site/index.html`: a self-contained project landing page, published with
  GitHub Pages.
- `scripts/bench.py`: throughput micro-benchmarks for the CSI analyzer, RSSI
  DSP and Hampel filter (speed, never accuracy).
- `tests/test_fuzz.py`: seeded fuzz/property tests for the row/CSV/MAT/NPY
  parsers, the series helpers, the room-state enum and the metrics renderer.
- `tests/test_sse_stress.py`: six concurrent SSE clients connect, read and
  disconnect; listeners are released and the server keeps serving.
- `.github/workflows/scheduled.yml`: weekly test + link-check health run.
- `docs/releasing.md` and a CI `build` job that builds the wheel/sdist and
  runs the installed `wraith` entry point.
- `scripts/datasets.py`: I/Q column support (`--real-prefix`/`--imag-prefix`)
  and a pure-Python MATLAB v5 `.mat` reader (numeric 1-D/2-D, zlib-compressed
  elements, both endiannesses).
- A first real-CSI validation run (Intel Wi-Fi CSI respiratory dataset,
  CC-BY-4.0) that fixed three analytics bugs: the analysis window is now
  duration-based, motion uses the max per-subcarrier RMS, and the phase term
  measures temporal change with a warm-up gate. Details and the honest
  negative results are in `docs/wraith.md`.

## [0.3.0] - 2026-12-23

### Added (physics & dataset toolkit, 2026-12-23)
- `scripts/nyquist.py`: band-feasibility guard (`fs/2` with a configurable
  safety margin) for breathing and heart-rate claims. `evaluate_g3.py --fs`
  consumes it, and `config/gates.json` now carries the bands plus the safety
  factor so the gate and the guard cannot disagree.
- `scripts/datasets.py`: stdlib-only importer (JSONL / JSON / CSV / NPY /
  MATLAB v5 MAT, with pure-Python `.npy` and `.mat` readers) that converts
  public CSI datasets into the canonical replay rows. `--dataset` tags
  provenance and prints the documented recipe; timestamps are only synthesized
  when `--fs` is given (never silently from a row index); `--strict` fails
  instead of skipping malformed input; per-run read/kept/skipped counts are
  reported. Per-dataset recipes (MM-Fi, SignFi, Widar, UT-HAR, Exposing the
  CSI) with verified layouts and licenses in `docs/datasets.md`.
- `scripts/evaluate_pose.py`: MPJPE (raw and root-aligned) plus PA-MPJPE
  (optimal scale/rotation/translation via Horn's quaternion method) and
  per-joint errors for replayed pose predictions. Tagged `benchmark`-tier:
  it scores predictions and is never evidence of live sensing.
- `docs/physics.md`: wavelength, `c/2B` range resolution, Fresnel zones,
  Doppler, Nyquist and antenna aperture, with what each implies for every
  capability claim.
- `docs/datasets.md`, `docs/research/wifi-sensing-deep-dive-2026-12-23.md`,
  `CODE_OF_CONDUCT.md`.
- Wraith's CSI snapshot exposes `nyquist_hz`, shown in the dashboard.

## [0.2.0] - 2026-12-23

### Added (Wraith: the no-hardware sensing app)
- `wraith/`: zero-dependency WiFi sensing app for the laptop you already own -
  live RSSI capture (Windows Native Wifi, Linux nmcli/iw, macOS airport/wdutil/
  system_profiler, universal ping-jitter proxy, UDP JSON feed), Hampel/baseline/
  coherence-gated DSP, multi-AP fusion, hysteretic room state and anomaly
  z-score, SQLite log, SSE dashboard, record/replay, calibration persistence,
  Prometheus `/metrics`, CSV/JSON export, opt-in webhooks, `--doctor` and
  `--headless --json`. Renamed from the RavenScope-style frontend.
- `wraith/csi.py`: genuine-CSI analytics - phase unwrapping/linear-trend
  removal, conjugate ratio, Hampel, motion/static variance-ratio subcarrier
  selection, Goertzel spectrum, breathing/motion band energies, a
  confidence-scored breathing estimate, Doppler profile and Fresnel
  modulation physics. It never derives CSI from RSSI; with no CSI it reports
  the tier locked.
- CSI sources with no extra hardware: `--csi-file` (JSONL from
  `csi_receiver.py`/`scope.py`, optional `--csi-follow`), `--csi-udp PORT`,
  and a clearly-labelled `--csi-demo` synthetic preview.
- `docs/wraith.md`; `wraith` console entry point; 71 new tests (262 total).

### Changed
- Merged #13 (integrations, scope/baseline/fuse scripts, docs, wiki).
- `paho-mqtt` requirement is now `>=2.2.0,<3` (supersedes stale PR #7, which
  was closed rather than merged because it predated recent main work).
- Issue #2 annotated: G1 remains the hardware-lane gate; the no-hardware lane
  does not depend on it.

### Added (frontend: ESP32/CSI input for RavenScope)
- `integrations/ravenscope/csi_udp.py`: a RavenScope capture backend that
  decodes ADR-018 CSI datagrams off UDP:5005, converts amplitudes to dB so
  the RSSI-tuned DSP sees a comparable residual scale, and exposes one link
  per node (`--csi-granularity node`) or per subcarrier. Sets
  `sectors = False` because subcarrier/node order carries no bearing.
- `integrations/ravenscope/apply.py`: idempotent installer that copies the
  backend into a RavenScope checkout and applies three anchored patches
  (`capture/__init__.py`, `cli.py`, `engine.py`) — exits 3 instead of
  guessing when the anchors are absent.
- `scripts/scope.py --follow PATH`: tail a JSONL that is still being written
  (joins at EOF, holds back partial lines, drops malformed rows, reopens on
  truncation), so the live graph reads the same file the backend records
  instead of competing for the UDP socket.
- `scripts/fake_csi_node.py`: synthetic ADR-018 talker (empty / walk / 20 s
  cycle) so the whole chain runs with no hardware. `[synthetic]`.
- `tests/test_ravenscope_csi_backend.py` (21 tests) + follow-mode tests in
  `tests/test_scope.py`. Suite: 184 tests.
- `docs/integrations/ravenscope-csi.md`: why the firmware needs **no**
  modification (config is NVS via `provision.py`), the DevKitC overlay that
  otherwise collapses CSI yield to 0 pps, the `csi-udp-poke.py` G1 remedy,
  and what amplitude cannot give (range 7.5 m at 20 MHz, no bearing, no
  breathing/HR/pose).

### Added (measurement rigor — implementable set from the 24-video WiFi-sensing corpus)
- Pre-registration instead of post-hoc windows: `scripts/segments.py`
  (G3 metronome plan + validator + operator cue schedule) and
  `scripts/trials.py` (canonical walk10/stationary/perturb protocols, with
  a validator). Both are written before capture; the evaluators are
  unchanged.
- `scripts/fuse.py`: multi-node fusion (`any` / `n-of-m` / `majority`, last
  known state carried forward, voting nodes only), `--report` scores each
  node plus the fused stream through `evaluate_g2.evaluate` — the upstream
  demos that worked used two or more boards.
- `scripts/baseline.py`: empty-room baseline as a first-class object
  (`mean + k*std` over the same amplitude-delta metric the receiver learns)
  plus a drift gate (`baseline_drift_max_pct`, exit 1 when drifted), because
  a baseline is only valid for its room and node count.
- `scripts/rssi_compare.py`: RSSI-vs-CSI A/B on identical rows — both arms
  share calibration/threshold/state code, so only feature granularity
  differs. Tests the "RSSI is coarser" claim, nothing else.
- `scripts/scope.py`: replay-only diagnostic signal scope (stdlib HTTP,
  loopback by default, zero external assets) that prints
  "not body tracking" on the page — a moving graph is not evidence.
- `csi_receiver.replay_events` takes `k`, so replay and the RSSI arm can
  share one heuristic path instead of monkeypatching the class.
- `config/gates.json`: `g2_fuse_min_nodes` (2) and `baseline_drift_max_pct`
  (25.0).
- Docs: harness section + layout in README, `docs/scope.md`, architecture
  tool list. 67 new tests (159 total), all synthetic.

### Explicitly not implemented (and why)
- Pose, identity/biometrics, weapon detection, rubble search, clinical
  vitals, consumer-router vision: denied by the repo's own evidence tiers
  and unreproduced upstream. mmWave and SAR remain pivot paths, not code.

## [0.1.2] — 2026-12-14

### Fixed (swarm batches 1–2: correctness, security, docs)
- No false PASS paths: BE-magic frames rejected (were garbage-parsed),
  G3 empty/min-sample segments fail closed, G2 unknown-time coverage
  and reversed trials invalid, multi-node scored per node (quorum
  reported beside all-pass), sustained-hit rule (≥2 s ON in first 10 s)
  + Wilson CI + median/p90 latency, evaluator exit codes reflect verdict.
- Receiver: seq-discontinuity skip, calibration minimum samples +
  recorded calibration stats, per-node fps + zero-frame stats windows,
  `--allow-source` CIDR allowlist, duplicate node-id/IP warnings.
- Stationary-presence diagnostic trial (reported, not gated) — the
  heuristic is a motion detector; G2 pass now reads accordingly.
- Ground-truth marker script (`scripts/marker.py`, sha256-cited trials),
  min-duration flicker/dwell normalization for control comparisons.
- Security: ESPHome API encryption + OTA password secrets, MQTT
  env credentials/TLS option, gitignore for presence outputs, CI
  SHA-pinning + `contents: read` + Python 3.10–3.12 matrix + tag/version
  guard, poke rate caps, broader secret scan.
- Docs/presentation: documentation index, spend-path reconciliation,
  evidence tiers applied, stale-status fixes, ≤20% operator alignment.

## [0.1.1] — 2026-12-14

### Added
- MQTT→JSONL capture for the ESPectre control arm, markdown link
  checker in CI, `make smoke` synthetic pipeline demo, episodes
  summarizer, receiver Tier-2 vitals stream + `--stats-out` JSONL,
  ESPHome templates verified against live docs.

## [0.1.0] — 2026-12-14

First public release: the complete host-side experiment system, ready for
the first physical node.

### Added (hour-loop passes, same day)
- G1 yield scorer (`scripts/evaluate_g1.py`): min-fps gate over receiver
  stats logs — the previously unscored `g1_min_hz` threshold now has a tool.
- G2 comparison verdict: both-axes / split-decision summary for the
  RuView-vs-ESPectre head-to-head.
- Receiver `--replay` mode: recorded amplitudes JSONL through the
  heuristic without UDP (learning-path Stage 2 tie-in).
- Architecture doc with mermaid system diagram; SVG banner; repo topics;
  MIT LICENSE; Makefile (`make check`); issue/PR templates; dependabot;
  SECURITY/CONTRIBUTING. ESPHome templates verified against live
  ESPHome docs (Context7).

### Added (initial system)
- DIY build guide (docs/diy-build.md): ESP32-S3 node + home 2.4 GHz router,
  ADR-018 CSI receiver (`scripts/csi_receiver.py`) with per-node adaptive
  presence heuristic and Tier-2 vitals-packet stream (`--vitals-out`).
- Gate evaluators: G2 presence scorer with ESPectre control-arm head-to-head
  and perturbation window; G3 paced-breathing MAE scorer (config/gates.json).
- Evidence loop: schema/secret-validated append-only log CLI
  (`.arduino/experiment-log.jsonl`), proof-stage discipline.
- Research adoption: landscape matrix (FOSS + proprietary), privacy-by-
  design rules, staged CSI learning path, alternatives pivot runbook,
  budget tiers (recommended 2-board buy ~$26–40), ESPHome Bermuda/LD2410
  pivot templates, repo-wide evidence-tier labeling.
- Step 0 host results: upstream verify.py PASS (bit-exact), wheel synthetic
  smoke PASS; Docker dashboard blocked (no runtime on host).
- CI: unittest suite + log validation on every push/PR.

### Known limitations
- No physical-node evidence yet: G1 (CSI yield) is the next gate.
- Receiver presence is an experimental heuristic ([heuristic] tier);
  vitals/pose outputs are node edge estimates, not measurements.
