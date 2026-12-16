# Signal scope (`scripts/scope.py`)

Signal display — not body tracking. No pose, no identity, no image.

A local, read-only oscilloscope for replayed CSI rows. It is a
calibration diagnostic for gates G2/G3 (empty room vs fan vs walk-in
as *signals*), not a product UI and not evidence of presence: scoring
stays with `csi_receiver.py` and the gate scripts. It draws no body,
skeleton, or camera view — amplitude lanes per subcarrier, an optional
phase heat strip, and the receiver ON/OFF band when rows carry it.

## Run

```
python3 scripts/scope.py --replay frames.jsonl [--port 8765] [--bind 127.0.0.1]
```

- Replay rows: JSONL `{"ts", "node_id", "amplitudes": [float, ...]}`
  (same shape `csi_receiver.py --replay` accepts), with optional
  `rssi`, `noise`/`noise_floor`, `phases`, and `state`
  (`present`/`absent`, or boolean `presence`/`on`).
- Replay only; no UDP listener here (the receiver owns UDP).
- Default plays once and keeps serving the final frame, so a
  screenshot stays honest. `--loop` replays continuously; `--once`
  is the explicit form of the default.
- Loopback bind by default. A non-loopback `--bind` requires
  `--allow-nonloopback` and prints a warning to stderr.
- Ctrl-C stops playback and serving cleanly.

## Implementation notes

- Python stdlib only (`ThreadingHTTPServer`); one inline page, zero
  external assets, works offline.
- The page self-polls `/data.json` every 500 ms instead of using SSE:
  stateless requests, no long-lived per-client threads, trivial
  clean shutdown.
- Pure, testable parts (`RingBuffer`, `downsample`, `build_state_band`,
  `build_html`, `load_replay`, `play_replay`) are imported directly by
  `tests/test_scope.py` with synthetic fixtures only.
