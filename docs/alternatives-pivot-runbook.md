# Alternatives pivot runbook — when a gate fails, what next

Triggers are the PLAN.md gates. Every path below was verified in the
2026-12-14 FOSS/closed-source research; license and status are as of then.

## If G1 fails (CSI yield: stalls, 0 pps, ENOMEM)

1. Bounded debugging first (PLAN.md Step 1 troubleshooting branch): AP rate
   config (2.4 GHz, not 802.11b), `scripts/csi_poke.py` traffic helper, spare board.
2. If firmware yield is the blocker, learn the capture stack directly:
   - Espressif `esp-csi` (Apache-2.0, https://github.com/espressif/esp-csi) —
     vendor source of the CSI itself, incl. `esp_wifi_sensing` demo.
   - ESP32-CSI-Tool (MIT, https://github.com/StevenMHernandez/ESP32-CSI-Tool) —
     reference collector (serial/SD CSV), stable if sleepy.
   - CSIKit (MIT, https://github.com/Gi-z/CSIKit) — parse any of the above.
3. Re-enter RuView only with a recorded, working capture pipeline.

## If G2 fails (presence false-fires / misses) — ESPectre control says clean

Your presence answer, in order of fidelity to "no camera, local, cheap":

| Option | Needs on person | Range/truth notes |
|---|---|---|
| **ESPectre motion** (already in PLAN Step 4b) | nothing | Motion only; cannot prove empty or count |
| **Bermuda** BLE trilateration (MIT, https://github.com/agittins/bermuda) | phone/watch/tag | Room-level true presence; RSSI multipath needs per-home calibration |
| **ESPHome LD2410/LD2450 mmWave** (~$6–15) | nothing | Still-presence + zones (LD2450 multi-target); no through-wall |
| **Aqara FP2** ($83, closed product) | nothing | Best buy-and-forget zones/multi-person; fall feature unverified; HA via HomeKit Controller |

Note the commercial lesson: ISP-bundled WiFi motion (Comcast/Cognitive) is
free and shipping, but motion-only alerts proved "effective but not
particularly useful" as a paid product (Plume). If you need *occupancy*,
pick BLE or mmWave above — don't keep tuning CSI heuristics past 2 iterations.

## If G3 fails (breathing MAE > 2 bpm paced)

- Treat RuView vitals as decoration. ESP32-CSI breathing is plausible-
  unproven field-wide (synthetic-validated DSP is the best OSS evidence).
- Working-ish paths: Seeed MR60BHA2 kit (~$23, ESPHome; breathing/HR only
  ≤1.5 m, one still person, fan/curtain interference documented) or
  Withings Sleep Analyzer ($130–200, cloud, sleep-focused, EU CE apnea
  screening). Neither is medical grade at home.

## If you still want pose/vitals research

- Pose: Person-in-WiFi 3D (Apache-2.0, Intel 5300 NIC rig, 91–125 mm joint
  error) is the honest ceiling; benchmarks SenseFi/CSI-Bench (MIT) for
  activity/gesture. No ESP32 live-pose implementation with published
  accuracy exists — budget research time accordingly.
- Heart rate: no credible WiFi OSS; mmWave datasets (VS_DATASET, MIT) only.

## Closed-source caution list (from research)

Not FOSS despite public code: PicoScenes core (Pro $1,500/2 seats),
Everything Presence firmwares (no license), Seeed MR60 ESPHome components
(no license), Apollo firmware (custom). Quote-only B2B: Vayyar Care,
Essence MDsense, Density. Verify license files before depending on any repo.
