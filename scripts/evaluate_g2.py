#!/usr/bin/env python3
"""Evaluate gate G2 (presence) for RuView and, optionally, the ESPectre control.

Event input: JSONL, one event per line: {"ts": <epoch|ISO8601>, "state": <str>}
  on-states:  present, motion, occupied, active, on
  off-states: absent, clear, away, empty, unoccupied, off
State holds until the next event. Trials input: JSON list
  [{"enter": <ts>, "exit": <ts>}, ...]
Empty-room window: "--empty START,END" (epoch or ISO8601).

Thresholds (config/gates.json, PLAN.md G2):
  empty-room "present" <= g2_empty_max_present_pct (default 20%)
  walk-in hit rate     >= g2_min_hit_rate (default 0.9)

Usage:
  python3 scripts/evaluate_g2.py --ruview events-ruview.jsonl \
      [--espectre events-espectre.jsonl] \
      --empty 1797206400,1797207000 --trials trials.json \
      [--config config/gates.json] [--out g2-result.json]
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ON_STATES = {"present", "motion", "occupied", "active", "on"}
OFF_STATES = {"absent", "clear", "away", "empty", "unoccupied", "off"}


def parse_ts(v) -> float:
    if isinstance(v, bool):
        raise ValueError(f"bool is not a timestamp: {v!r}")
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    try:
        return float(s)  # epoch seconds given as a numeric string (CLI args)
    except ValueError:
        pass
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _parse_event_line(line, i):
    try:
        obj = json.loads(line)
        state = str(obj["state"]).strip().lower()
        ts = parse_ts(obj["ts"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"line {i}: malformed event ({exc})") from exc
    if state in ON_STATES:
        on = True
    elif state in OFF_STATES:
        on = False
    else:
        raise ValueError(f"line {i}: unknown state {state!r}")
    return ts, on, obj.get("node_id", 0)


def load_events_by_node(path) -> dict:
    """Group events by node_id (default 0). Multi-node files must be
    scored per node — interleaving nodes into one boolean stream would
    let one node's 'absent' cancel another's 'present'."""
    by_node = {}
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        ts, on, node_id = _parse_event_line(line, i)
        by_node.setdefault(node_id, []).append((ts, on))
    for events in by_node.values():
        events.sort(key=lambda e: e[0])
    return by_node


def load_events(path) -> list:
    """Single-node events. Raises if the file mixes multiple node_ids —
    use load_events_by_node and score per node instead."""
    by_node = load_events_by_node(path)
    if len(by_node) > 1:
        raise ValueError(
            f"{path}: {len(by_node)} distinct node_id values; "
            "score per node (load_events_by_node / evaluate_source), "
            "do not merge timelines"
        )
    return next(iter(by_node.values())) if by_node else []


def state_at(events, t):
    state = False
    for ts, on in events:
        if ts <= t:
            state = on
        else:
            break
    return state


def fraction_on(events, start, end):
    if end <= start:
        raise ValueError("empty window: end must be after start")
    total_on = 0.0
    cursor = start
    state = state_at(events, start)
    for ts, on in events:
        if ts <= start:
            continue
        if ts >= end:
            break
        if state:
            total_on += ts - cursor
        cursor = ts
        state = on
    if state:
        total_on += end - cursor
    return 100.0 * total_on / (end - start)


def detection_latency(events, enter_ts, search_end):
    if state_at(events, enter_ts):
        return 0.0
    for ts, on in events:
        if enter_ts < ts <= search_end and on:
            return ts - enter_ts
    return None


def filter_min_duration(events, min_s):
    """Drop state segments shorter than min_s (flicker/hysteresis
    normalization, e.g. ESPHome delayed_off dwell). The final segment
    is open-ended and always kept. Adjacent equal states coalesce."""
    if min_s <= 0 or len(events) < 2:
        return list(events)
    kept = []
    for i, (ts, on) in enumerate(events):
        if i + 1 < len(events) and (events[i + 1][0] - ts) < min_s:
            continue
        kept.append((ts, on))
    out = []
    for ts, on in kept:
        if out and out[-1][1] == on:
            continue
        out.append((ts, on))
    return out


def wilson_ci95(hits, total):
    if not total:
        return (None, None)
    z = 1.959964
    p = hits / total
    denom = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denom
    margin = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denom
    return (max(0.0, round(center - margin, 3)), min(1.0, round(center + margin, 3)))


def evaluate(
    events, empty_window, trials, thresholds, perturb_window=None, min_duration_s=0.0
) -> dict:
    if min_duration_s:
        events = filter_min_duration(events, float(min_duration_s))
    start, end = empty_window
    # Coverage: time before the first event is UNKNOWN, not observed-absent.
    covered = bool(events) and events[0][0] <= start
    pct = fraction_on(events, start, end) if covered else None
    hit_min_on = thresholds.get("g2_hit_min_on_s", 2.0)
    hit_window = thresholds.get("g2_hit_window_s", 10.0)
    results = []
    walk_results = []
    for tr in trials:
        kind = tr.get("kind", "walk")
        enter = parse_ts(tr["enter"])
        exit_ = parse_ts(tr["exit"])
        if exit_ <= enter:
            r = {
                "enter": enter,
                "exit": exit_,
                "kind": kind,
                "detected": False,
                "latency_s": None,
                "invalid": True,
            }
            results.append(r)
            if kind != "stationary":
                walk_results.append(r)
            continue
        if kind == "stationary":
            # Diagnostic: % present while seated still. The amplitude-delta
            # heuristic is a motion detector, so expect low here — reported,
            # not gated (see oracle risk 3 / PLAN G2).
            stat_pct = (
                round(fraction_on(events, enter, exit_), 2)
                if events and events[0][0] <= enter
                else None
            )
            results.append(
                {
                    "enter": enter,
                    "exit": exit_,
                    "kind": kind,
                    "detected": None,
                    "latency_s": None,
                    "present_pct": stat_pct,
                }
            )
            continue
        lat = detection_latency(events, enter, exit_)
        detected = False
        if lat is not None:
            # Sustained-hit rule: >= hit_min_on seconds ON within the first
            # hit_window seconds after enter. A one-frame blip is not a hit.
            w_end = min(exit_, enter + hit_window)
            on_s = (
                fraction_on(events, enter, w_end) / 100.0 * (w_end - enter)
                if w_end > enter
                else 0.0
            )
            detected = on_s >= hit_min_on
        r = {
            "enter": enter,
            "exit": exit_,
            "kind": kind,
            "detected": detected,
            "latency_s": lat,
        }
        results.append(r)
        walk_results.append(r)
    hits = sum(1 for r in walk_results if r["detected"])
    total = len(walk_results)
    hit_rate = (hits / total) if total else 0.0
    latencies = sorted(
        r["latency_s"]
        for r in walk_results
        if r["detected"] and r["latency_s"] is not None
    )
    if latencies:
        median_lat = (
            latencies[len(latencies) // 2]
            if len(latencies) % 2
            else round(
                (latencies[len(latencies) // 2 - 1] + latencies[len(latencies) // 2])
                / 2,
                3,
            )
        )
        p90_lat = latencies[max(0, int(0.9 * len(latencies) + 0.999) - 1)]
    else:
        median_lat = p90_lat = None
    passed = (
        bool(total)
        and pct is not None
        and pct <= thresholds["g2_empty_max_present_pct"]
        and hit_rate >= thresholds["g2_min_hit_rate"]
    )
    perturb_pct = None
    if perturb_window and events and events[0][0] <= perturb_window[0]:
        perturb_pct = round(
            fraction_on(events, perturb_window[0], perturb_window[1]), 2
        )
    return {
        "empty_present_pct": round(pct, 2) if pct is not None else None,
        "perturb_present_pct": perturb_pct,
        "trials_total": total,
        "hits": hits,
        "hit_rate": round(hit_rate, 3),
        "hit_rate_ci95": list(wilson_ci95(hits, total)),
        "median_latency_s": median_lat,
        "p90_latency_s": p90_lat,
        "min_duration_applied": float(min_duration_s or 0.0),
        "trial_results": results,
        "pass": passed,
    }


def compare_verdict(ruview_res, espectre_res) -> str:
    """One-line head-to-head: empty-room safety vs walk-in detection."""
    if (
        ruview_res.get("empty_present_pct") is None
        or espectre_res.get("empty_present_pct") is None
    ):
        return (
            "comparison unavailable: empty-room coverage incomplete "
            "for at least one system (events must start at/before the window)."
        )
    ru_safer = ruview_res["empty_present_pct"] < espectre_res["empty_present_pct"]
    esp_safer = espectre_res["empty_present_pct"] < ruview_res["empty_present_pct"]
    ru_hits = ruview_res["hit_rate"] > espectre_res["hit_rate"]
    esp_hits = espectre_res["hit_rate"] > ruview_res["hit_rate"]
    if ru_safer and ru_hits:
        return (
            "RuView wins both axes: lower empty-room present % and "
            "higher walk-in hit rate than the ESPectre control."
        )
    if esp_safer and esp_hits:
        return (
            "ESPectre wins both axes: lower empty-room present % and "
            "higher walk-in hit rate than RuView."
        )
    if ru_safer and esp_hits:
        return (
            "split decision: RuView is safer on empty-room present %, "
            "ESPectre detects more walk-ins. Judge by which failure matters here."
        )
    if esp_safer and ru_hits:
        return (
            "split decision: ESPectre is safer on empty-room present %, "
            "RuView detects more walk-ins. Judge by which failure matters here."
        )
    return "tie / no clear winner on empty-room % and hit rate."


def load_thresholds(config_path=None, defaults=None) -> dict:
    """Shared threshold loader (used by G1/G2/G3/smoke): start from
    `defaults` (or G2 defaults), overlay config file keys if present."""
    merged = (
        dict(defaults)
        if defaults is not None
        else {"g2_empty_max_present_pct": 20.0, "g2_min_hit_rate": 0.9}
    )
    if config_path and Path(config_path).exists():
        merged.update(json.loads(Path(config_path).read_text(encoding="utf-8")))
    return merged


def evaluate_source(
    path, empty_window, trials, thresholds, perturb_window=None, min_duration_s=0.0
) -> dict:
    """Evaluate one events file. Single-node files return the flat
    evaluate() result; multi-node files return per-node results with
    pass = all nodes pass (timelines are never merged). quorum_pass
    (>= half of nodes pass) is reported beside it for diagnosis."""
    by_node = load_events_by_node(path)
    if len(by_node) <= 1:
        ev = next(iter(by_node.values())) if by_node else []
        return evaluate(
            ev, empty_window, trials, thresholds, perturb_window, min_duration_s
        )
    nodes = {
        str(k): evaluate(
            v, empty_window, trials, thresholds, perturb_window, min_duration_s
        )
        for k, v in sorted(by_node.items(), key=lambda kv: str(kv[0]))
    }
    passes = sum(1 for r in nodes.values() if r["pass"])
    return {
        "nodes": nodes,
        "pass": passes == len(nodes),
        "quorum_pass": passes * 2 >= len(nodes),
        "nodes_passing": passes,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ruview", required=True, help="RuView events JSONL")
    ap.add_argument(
        "--espectre", default=None, help="ESPectre control events JSONL (Step 4b)"
    )
    ap.add_argument("--empty", required=True, help="START,END empty-room window")
    ap.add_argument(
        "--perturb",
        default=None,
        help="START,END perturbation window (fan/microwave test), "
        "reported as perturb_present_pct (diagnostic, not gated)",
    )
    ap.add_argument(
        "--min-duration",
        type=float,
        default=None,
        help="drop state segments shorter than this many seconds before "
        "scoring (flicker/dwell normalization; default from config, else 0)",
    )
    ap.add_argument("--trials", required=True, help="trials JSON file")
    ap.add_argument("--config", default="config/gates.json")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    thresholds = load_thresholds(args.config)
    min_duration_s = (
        args.min_duration
        if args.min_duration is not None
        else thresholds.get("g2_min_duration_s", 0.0)
    )
    try:
        start_s, end_s = args.empty.split(",", 1)
        empty_window = (parse_ts(start_s), parse_ts(end_s))
        trials = json.loads(Path(args.trials).read_text(encoding="utf-8"))
        perturb_window = None
        if args.perturb:
            p_s, p_e = args.perturb.split(",", 1)
            perturb_window = (parse_ts(p_s), parse_ts(p_e))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = {
        "gate": "G2",
        "thresholds": {
            k: thresholds[k] for k in ("g2_empty_max_present_pct", "g2_min_hit_rate")
        },
    }
    try:
        report["ruview"] = evaluate_source(
            args.ruview,
            empty_window,
            trials,
            thresholds,
            perturb_window,
            min_duration_s,
        )
        if args.espectre:
            report["espectre_control"] = evaluate_source(
                args.espectre,
                empty_window,
                trials,
                thresholds,
                perturb_window,
                min_duration_s,
            )
    except (ValueError, OSError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.espectre:
        if (
            "nodes" not in report["ruview"]
            and "nodes" not in report["espectre_control"]
        ):
            report["comparison_verdict"] = compare_verdict(
                report["ruview"], report["espectre_control"]
            )
        else:
            report["comparison_verdict"] = (
                "multi-node file(s): compare per-node results in 'nodes'."
            )
        report["comparison"] = (
            "ESPectre senses motion (cannot prove empty/count people); "
            "compare event timelines, not occupancy claims. See PLAN.md Step 4b."
        )
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["ruview"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
