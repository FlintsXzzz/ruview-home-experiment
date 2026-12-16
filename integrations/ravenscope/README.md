# RavenScope CSI backend — install

Drop-in that gives [RavenScope](https://github.com/tmanish/raven-scope) an
ESP32/CSI capture backend, so `raven-scope --backend csi` consumes the
frames RuView's ESP32 firmware streams to UDP:5005 (ADR-018) instead of
RSSI from your laptop.

Full rationale, the firmware truth, and the physics ceiling:
[`docs/integrations/ravenscope-csi.md`](../../docs/integrations/ravenscope-csi.md).

## Install

```bash
git clone https://github.com/tmanish/raven-scope ../raven-scope   # v0.1.0
python3 integrations/ravenscope/apply.py ../raven-scope --check   # dry run
python3 integrations/ravenscope/apply.py ../raven-scope
```

`apply.py` copies `csi_udp.py` into `ravenscope/capture/`, patches three call
sites, byte-compiles them, and imports the module to confirm it works. It is
idempotent (`already present` on the second run) and exits 3 if an anchor is
missing — that means a different RavenScope version, so check the anchors in
the doc rather than letting it guess.

Undo: `python3 integrations/ravenscope/apply.py ../raven-scope --revert`.

## Run

```bash
cd ../raven-scope
python3 -m ravenscope --backend csi --calibrate 30 \
    --interval 0.2 --csi-record /tmp/csi-live.jsonl
```

| Flag | Default | Meaning |
|---|---|---|
| `--csi-bind` | `0.0.0.0` | UDP bind address |
| `--csi-port` | `5005` | port the nodes stream to |
| `--csi-nodes` | all | comma-separated node ids to accept |
| `--csi-granularity` | `node` | one link per node, or per subcarrier |
| `--csi-record` | off | append frames as JSONL for `scripts/scope.py` |

No board yet? `python3 scripts/fake_csi_node.py --scenario cycle` sends real
ADR-018 datagrams from a simulator; the graph and the state machine behave
exactly as they will with hardware. `[synthetic]` — it proves the plumbing,
not the physics.

## Live signal graph

```bash
python3 scripts/scope.py --follow /tmp/csi-live.jsonl
```

Signals only: no pose, no identity, no image, and a moving trace is not
evidence of presence.
