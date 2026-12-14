# Privacy by design (adopted from the 802.11bf debate + carrier lessons)

WiFi/mmWave presence sensing observes people without their carrying
anything — and through walls. The IEEE 802.11bf standard (published
Sep 2025) standardized sensing measurements but **rejected privacy
protections during drafting** ("the definition of sensing privacy is not
clear"); follow-on work covers device-joining, not what radios reveal
about a room. Carrier products (e.g. Comcast WiFi Motion) are opt-in by
default, yet list motion data as collected and disclosable under legal
process. This project therefore self-governs:

## Rules for this build

1. **Local-only by default.** The DIY path (`csi_receiver.py` → JSONL on
   your laptop) sends nothing to any cloud. No telemetry, no accounts.
2. **Opt-in for the household.** Everyone who lives in or regularly
   enters the sensed rooms is told a CSI presence sensor is running.
   Guests: mention it or pause the receiver (`Ctrl-C`, empty-room
   windows in your logs double as off periods).
3. **Data minimization.** Events JSONL stores timestamps + state only.
   The Tier-2 vitals file (`--vitals-out`) is opt-in and separate —
   don't enable it unless you're measuring G3. No raw CSI retention
   plan = no raw CSI retention: receiver keeps only the previous
   frame's amplitudes in memory.
4. **Retention is manual and short.** Delete `events*.jsonl` /
   `vitals*.jsonl` when the gate verdict is logged; keep only the
   aggregated gate result JSON in evidence. Presence timelines reveal
   sleep/wake routines — treat them like logs, not telemetry.
5. **No secrets in git.** WiFi passwords live in a local password-file
   (gitignored); tokens are generated per-run and never committed
   (`scripts/evidence_log.py` refuses entries containing them).
6. **LAN hygiene.** Receiver binds your LAN by design (nodes must reach
   it) — keep UDP/5005 firewalled to your subnet, HTTP dashboards (if
   used) loopback-only, and never expose the DIY receiver or RuView
   server/MCP bridge to the internet (see the CVE-2026-59726 note in
   the research summary: unauthenticated bridges are the failure mode).

## What this project will not do

- No person identification/tracking across days, no camera pairing for
  identity, no uploading event streams to third parties, no inferring
  health conditions. Breathing/HR outputs (if ever enabled) are
  experimental heuristics for a hobby measurement — never medical,
  safety, or monitoring-of-others use.
