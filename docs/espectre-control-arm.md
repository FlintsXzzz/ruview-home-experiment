# ESPectre control arm (PLAN.md Step 4b) — setup & recording checklist

ESPectre (https://github.com/francescopace/espectre, GPL-3.0) is an ESP32
WiFi-CSI **motion** sensor with published datasets/weights and ESPHome/MQTT/
Matter Home Assistant support. It runs side-by-side with the RuView mesh
during gate G2 so presence is judged head-to-head. It detects motion; by its
own docs it cannot identify people, count them, or prove a room empty —
compare event timelines, not occupancy claims.

## Setup (one-time)

1. Flash the optional 4th ESP32-S3-DevKitC-1 with ESPectre following the
   upstream repo's ESPHome getting-started docs (do not copy YAML from
   memory — the component API is upstream's to version).
2. Place it in the test room, waves crossing the room center, like the
   RuView nodes. Photograph placement → `.arduino/evidence/system/`.
3. NTP-sync the aggregator host and the ESPHome host so both systems'
   timestamps align (the evaluator assumes one clock).
4. Confirm ESPHome/MQTT state entities update on motion in HA (or the
   ESPectre console) before running trials.

## Recording events for the evaluator

Gate G2 is scored by `scripts/evaluate_g2.py`, which consumes JSONL events:

```jsonl
{"ts": 1797206400, "state": "motion"}
{"ts": 1797206460, "state": "clear"}
```

- `ts`: epoch seconds (float) or ISO8601 UTC — both accepted.
- `state`: on-states `present|motion|occupied|active|on`;
  off-states `absent|clear|away|empty|unoccupied|off`.
- RuView: export presence state changes from the sensing server/MQTT entities.
- ESPectre: capture its ESPHome/MQTT motion state with
  `scripts/mqtt_to_jsonl.py` (needs `pip install paho-mqtt`, see
  `requirements.txt`):
  `python3 scripts/mqtt_to_jsonl.py --host <HA_HOST> --topic "esphome/<node>/sensor/motion/state" --out events-espectre.jsonl`
  — dedupes state changes and emits the same JSONL shape. Verify the
  exact topic from your ESPHome config/HA entity first.
- Trials file: `[{"enter": <ts>, "exit": <ts>}, ...]` — one entry per
  walk-in/walk-out; the evaluator searches for the first on-event inside.

## Run

```bash
python3 scripts/evaluate_g2.py \
  --ruview events-ruview.jsonl --espectre events-espectre.jsonl \
  --empty START,END --trials trials.json \
  --config config/gates.json --out .arduino/evidence/system/g2-result.json
```

Empty-room window (`--empty START,END`) = the same 10 min for both systems.
Pass `--min-duration 2` to both evaluations to normalize dwell/flicker
semantics (ESPHome delayed_off vs frame-level flips) before comparing;
the applied value is recorded in the result JSON.

## Interpretation (from PLAN.md Step 4b)

- ESPectre clean + RuView noisy → RuView heuristics fail in this room.
- Both noisy → hostile RF environment; fix environment, rerun.
- Both clean → presence/motion is real; RuView must prove value at G3.

Evidence stage: `system` (integrated scenario). Synthetic fixtures in
`tests/` validate evaluator arithmetic only — never log them as evidence.
