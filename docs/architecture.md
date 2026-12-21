# Architecture

How radio waves become a gate verdict.

```mermaid
flowchart LR
    subgraph Room["Room (2.4 GHz)"]
        AP[Home router AP<br/>illuminator]
        P[Person]
        N1[ESP32-S3 node 1<br/>RuView fw]
        N2[ESP32-S3 node 2<br/>ESPectre fw - control]
        AP -->|CSI disturbed by P| N1
        AP -->|CSI disturbed by P| N2
    end
    N1 -->|UDP ADR-018 :5005<br/>~20 Hz CSI frames| RX[csi_receiver.py<br/>presence heuristic]
    N1 -->|UDP vitals 1 Hz<br/>Tier-2 edge DSP| RX
    N2 -->|ESPHome / MQTT| HA[Home Assistant<br/>motion events]
    RX -->|events JSONL| G2[evaluate_g2.py<br/>G2 + control compare]
    RX -->|vitals JSONL| G3[evaluate_g3.py<br/>G3 paced breathing]
    HA -.->|event export| G2
    G2 --> LOG[.arduino/experiment-log.jsonl<br/>evidence, proof-staged]
    G3 --> LOG
```

## Data flow & trust boundaries

1. **Sensing:** ESP32 captures per-subcarrier I/Q from AP frames
   (1 antenna; subcarrier count varies by bandwidth/packet type per
   Espressif CSI docs). RuView firmware streams ADR-018
   (UDP/5005, ~20 Hz) plus 1 Hz Tier-2 vitals packets computed on-node [heuristic].
2. **Aggregation (your laptop):** `csi_receiver.py` parses frames,
  calibrates 60 s of empty-room baseline per node, emits presence
   state-change events. Vitals packets are logged separately as
   cross-check data — node estimates, never ground truth.
3. **Control arm:** ESPectre node (separate firmware/board) reports
   motion to Home Assistant; its exported event timeline is scored by
   the same G2 evaluator — head-to-head, same trials, same clock.
4. **Scoring:** `evaluate_g2.py` (empty-room %, walk-in hits/latency,
   perturbation %) and `evaluate_g3.py` (paced-breathing MAE) judge
   against `config/gates.json`. Outputs are JSON artifacts. Their inputs
   are pre-registered before capture (`segments.py` for G3 pacing,
   `trials.py` for walk/stationary/perturb windows), and with two or more
   boards the streams are fused first (`fuse.py`, per-node rows kept in the
   same report). `baseline.py` records the empty-room baseline per room and
   gates drift between runs — a drifted baseline retires older G2 numbers.
5. **Evidence:** every step appends a proof-staged entry
   (host → target → system → deployment) via `evidence_log.py`; no stage upgrades
   another. Synthetic fixtures validate arithmetic only.

Diagnostic aid, not a result: `scope.py --replay dump.jsonl` serves a
loopback-only trace view of per-subcarrier amplitude/phase for calibration
work. It draws signals, never bodies — the page says "not body tracking"
because a moving graph invites exactly the inference the gates exist to test.

## Failure modes by layer

| Layer | Failure | Detected by |
|---|---|---|
| RF/env | AP rate config, fans, multipath | G1 fps + G2 empty/perturb windows |
| Firmware | 0 pps, stalls, ENOMEM | receiver stats (fps/bad/other counters) |
| Heuristic | false present, edge flicker | G2 vs ESPectre control timeline |
| Evidence | synthetic mistaken for real | proof_stage field + tier labels |
