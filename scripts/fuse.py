#!/usr/bin/env python3
"""Fuse multi-node presence events and compare fused vs per-node scores.

WHY: evaluate_g2.py scores a single merged event list, but every credible
upstream demo used >= 2 ESP32 boards and the documented failure mode
(#2522: 99.6% "present" in an empty room) reads as a calibration/fusion
problem. `load_events_by_node` already exists in evaluate_g2 yet nothing
consumes it. This module fills that gap: it merges per-node timelines under
an explicit policy (any / n-of-m / majority) and reports the fused verdict
next to each node's own verdict, so "does fusion actually help?" becomes a
measurement instead of an assumption.

Fused rows use `node_id` 0 as a pseudo-node. Real node ids arrive from the
firmware ADR-018 header as an unsigned byte and start at 1 in practice
(docs/diy-build.md says "Add nodes 2-3"; tests/test_csi_receiver.py builds
frames with node_id=1). No evidence of a real node_id 0 was found, so 0 is
safe as the fused marker.

Usage:
  python3 scripts/fuse.py --events events.jsonl --out fused.jsonl
  python3 scripts/fuse.py --events events.jsonl --policy n-of-m \
      --min-nodes 2 --out fused.jsonl
  python3 scripts/fuse.py --events events.jsonl --report \
      --empty 1797206400,1797207000 --trials trials.json
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import evaluate_g2

ON_STATES = {"present", "motion", "occupied", "active", "on"}
OFF_STATES = {"absent", "clear", "away", "empty", "unoccupied", "off"}
POLICIES = ("any", "n-of-m", "majority")


class EventMap(dict):
    """node_id -> [(ts, state)]; `.skipped` counts malformed input rows."""

    def __init__(self):
        super().__init__()
        self.skipped = 0


def _parse_ts(value) -> float:
    if isinstance(value, bool):
        raise ValueError(f"bool is not a timestamp: {value!r}")
    return float(value)


def _normalize_state(value) -> str:
    state = str(value).strip().lower()
    if state in ON_STATES:
        return "present"
    if state in OFF_STATES:
        return "absent"
    raise ValueError(f"unknown state {value!r}")


def _is_present(state) -> bool:
    if isinstance(state, bool):
        return state
    return _normalize_state(state) == "present"


def load_events_by_node(path) -> dict:
    """Group {"ts", "state", "node_id"} rows by node.

    Rows without a node_id belong to node 0. Malformed rows (bad JSON,
    missing ts, unknown state, non-numeric node id) are skipped silently
    but counted on the returned mapping's `.skipped` attribute.
    """
    by_node = EventMap()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            ts = _parse_ts(row["ts"])
            state = _normalize_state(row["state"])
            node = row.get("node_id", 0)
            node = 0 if node is None else int(node)
        except (ValueError, TypeError, KeyError, AttributeError):
            by_node.skipped += 1
            continue
        by_node.setdefault(node, []).append((ts, state))
    for events in by_node.values():
        events.sort(key=lambda event: event[0])
    return by_node


def fuse(per_node, policy="any", min_nodes=2) -> list:
    """Merge per-node timelines into one [(ts, state)] stream.

    The output timestamps are the sorted union of every node timestamp. At
    each timestamp a node's state is its last known state; a node that has
    not spoken yet is unknown and does not vote. Voting nodes are therefore
    nodes with at least one observation at or before that timestamp.

    Policies over the voting nodes:
      "any"      present if at least one voting node is present.
      "n-of-m"   present if at least `min_nodes` voting nodes are present.
      "majority" present if strictly more than half are present.
    With no voting nodes the fused state is "absent".
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r} (expected one of {POLICIES})")
    by_ts = {}
    for node, events in per_node.items():
        for ts, state in events:
            by_ts.setdefault(ts, []).append((node, state))
    last_known = {}
    fused = []
    for ts in sorted(by_ts):
        for node, state in by_ts[ts]:
            last_known[node] = state
        voting = len(last_known)
        present = sum(1 for state in last_known.values() if _is_present(state))
        if voting == 0:
            state = "absent"
        elif policy == "any":
            state = "present" if present else "absent"
        elif policy == "n-of-m":
            state = "present" if present >= min_nodes else "absent"
        else:  # majority
            state = "present" if present * 2 > voting else "absent"
        fused.append((ts, state))
    return fused


def to_rows(fused, node_id=0) -> list:
    """Convert a fused stream to evaluator-compatible JSONL rows.

    `node_id` 0 marks the fused pseudo-node: real firmware node ids are an
    unsigned byte that starts at 1 in practice, so 0 never collides.
    """
    return [{"ts": ts, "state": state, "node_id": node_id} for ts, state in fused]


def _to_bool_events(events) -> list:
    return [(ts, _is_present(state)) for ts, state in events]


def _score(result) -> tuple:
    empty = result.get("empty_present_pct")
    return (
        1 if result.get("pass") else 0,
        result.get("hit_rate") or 0.0,
        -(empty if empty is not None else 1e9),
    )


def _winner_line(results) -> str:
    nodes = {k: v for k, v in results.items() if k.startswith("node_")}
    fused = results["fused"]
    if not nodes:
        return (
            "winner: fused only (no single-node sources): "
            f"hit_rate={fused['hit_rate']} empty={fused['empty_present_pct']}% "
            f"pass={fused['pass']}"
        )
    best_label, best = max(nodes.items(), key=lambda kv: _score(kv[1]))
    if fused["pass"] and not best["pass"]:
        verdict = "fused passes where the best single node does not"
    elif best["pass"] and not fused["pass"]:
        verdict = "best single node passes where fused does not"
    elif fused["pass"] and best["pass"]:
        verdict = "fused and best single node both pass"
    else:
        verdict = "neither fused nor best single node passes"
    return (
        f"winner: {verdict}: fused hit_rate={fused['hit_rate']} "
        f"empty={fused['empty_present_pct']}% vs {best_label} "
        f"hit_rate={best['hit_rate']} empty={best['empty_present_pct']}%"
    )


def compare_sources(
    per_node, empty_window, trials, thresholds, policy="any", min_nodes=2
) -> dict:
    """Score every node's stream and the fused stream with evaluate_g2.

    Returns {source_label: result_dict} with labels node_<id> plus "fused",
    and a "winner" line describing fused versus the best single node.
    """
    results = {}
    for node in sorted(per_node, key=str):
        results[f"node_{node}"] = evaluate_g2.evaluate(
            _to_bool_events(per_node[node]), empty_window, trials, thresholds
        )
    results["fused"] = evaluate_g2.evaluate(
        _to_bool_events(fuse(per_node, policy, min_nodes)),
        empty_window,
        trials,
        thresholds,
    )
    results["winner"] = _winner_line(results)
    return results


def _format_table(results) -> str:
    labels = [k for k in results if k != "winner"]
    width = max([len("source")] + [len(k) for k in labels])
    header = (
        f"{'source':<{width}} {'empty_present_pct':>17} {'hit_rate':>8} "
        f"{'median_latency_s':>16} {'pass':>5}"
    )
    lines = [header]
    for label in labels:
        r = results[label]
        lines.append(
            f"{label:<{width}} {str(r['empty_present_pct']):>17} "
            f"{str(r['hit_rate']):>8} {str(r['median_latency_s']):>16} "
            f"{str(r['pass']):>5}"
        )
    lines.append(results["winner"])
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--events", required=True, help="multi-node events JSONL")
    ap.add_argument(
        "--policy", choices=POLICIES, default="any", help="fusion policy (default any)"
    )
    ap.add_argument(
        "--min-nodes",
        type=int,
        default=None,
        help="present-node threshold for n-of-m (default: config g2_fuse_min_nodes, else 2)",
    )
    ap.add_argument("--out", default=None, help="write fused JSONL here")
    ap.add_argument("--report", action="store_true", help="score each node and fused")
    ap.add_argument("--empty", default=None, help="START,END empty-room window")
    ap.add_argument("--trials", default=None, help="trials JSON file")
    ap.add_argument("--config", default="config/gates.json")
    args = ap.parse_args(argv)

    try:
        per_node = load_events_by_node(args.events)
        min_nodes = args.min_nodes
        if min_nodes is None:
            min_nodes = int(
                evaluate_g2.load_thresholds(args.config).get("g2_fuse_min_nodes", 2)
            )
        fused = fuse(per_node, args.policy, min_nodes)
        if args.out:
            rows = to_rows(fused)
            Path(args.out).write_text(
                "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
            )
        if args.report:
            if not args.empty or not args.trials:
                raise ValueError(
                    "--report requires --empty START,END and --trials FILE"
                )
            start_s, end_s = args.empty.split(",", 1)
            empty_window = (evaluate_g2.parse_ts(start_s), evaluate_g2.parse_ts(end_s))
            trials = json.loads(Path(args.trials).read_text(encoding="utf-8"))
            if not isinstance(trials, list):
                raise ValueError("--trials must be a JSON list of trial objects")
            thresholds = evaluate_g2.load_thresholds(args.config)
            results = compare_sources(
                per_node, empty_window, trials, thresholds, args.policy, min_nodes
            )
            print(_format_table(results))
        elif not args.out:
            print(
                f"fused {len(fused)} events from {len(per_node)} nodes "
                f"({per_node.skipped} malformed rows skipped)"
            )
        else:
            print(
                f"fused {len(fused)} events from {len(per_node)} nodes "
                f"({per_node.skipped} malformed rows skipped) -> {args.out}"
            )
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
