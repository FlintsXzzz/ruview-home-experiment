#!/usr/bin/env python3
"""Append-only evidence log for the RuView home experiment.

Schema (one JSON object per line in .arduino/experiment-log.jsonl):
  ts, step, proof_stage, board, firmware, server_digest,
  action, observed, expected, verdict, artifact

proof_stage: host | target | system | deployment  (build/upload/hardware
evidence never upgrades the stage above it)
verdict:     unverified | pass | fail | blocked

Usage:
  python3 scripts/evidence_log.py validate .arduino/experiment-log.jsonl
  python3 scripts/evidence_log.py add .arduino/experiment-log.jsonl \
      --step g2 --proof-stage system --action "empty-room window" \
      --observed "present 12% of window" --expected "present <20%" \
      --verdict pass --artifact evidence/system/g2.log
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

FIELDS = [
    "ts",
    "step",
    "proof_stage",
    "board",
    "firmware",
    "server_digest",
    "action",
    "observed",
    "expected",
    "verdict",
    "artifact",
]
PROOF_STAGES = {"host", "target", "system", "deployment"}
VERDICTS = {"unverified", "pass", "fail", "blocked"}
# Keyword-bearing assignments. The original heuristic is kept (it also
# catches `bearer <value>`); token/api_key/authorization are only flagged
# when assigned with an explicit `:` or `=`, so prose such as "token
# bucket" stays clean.
SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|api[_-]?token|secret|bearer)\b\s*[:=\s]\s*\S+"
)
SECRET_ASSIGN_RE = re.compile(r"(?i)\b(token|api[_-]?key|authorization)\b\s*[:=]\s*\S+")

# Key-shaped credentials, mirroring opsd's src/lib/redact.mjs shapes.
SECRET_SHAPE_RES = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),  # OpenAI/Anthropic-style keys
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),  # GitHub classic tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),  # GitHub fine-grained
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}"),  # AWS access key ids
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),  # Slack tokens
    re.compile(  # JWTs: three base64url segments, header starts with eyJ
        r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"
    ),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),  # PEM private keys
    re.compile(  # credentials embedded in a URL: scheme://user:pass@host
        r"\b[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@", re.IGNORECASE
    ),
]
SECRET_RES = [SECRET_RE, SECRET_ASSIGN_RE, *SECRET_SHAPE_RES]


def validate_entry(entry: dict) -> list[str]:
    errors = []
    for f in FIELDS:
        if f not in entry:
            errors.append(f"missing field: {f}")
    stage = entry.get("proof_stage")
    if stage is not None and stage not in PROOF_STAGES:
        errors.append(
            f"bad proof_stage: {stage!r} (expected one of {sorted(PROOF_STAGES)})"
        )
    verdict = entry.get("verdict")
    if verdict is not None and verdict not in VERDICTS:
        errors.append(f"bad verdict: {verdict!r} (expected one of {sorted(VERDICTS)})")
    for k, v in entry.items():
        if isinstance(v, str) and any(rex.search(v) for rex in SECRET_RES):
            errors.append(
                f"possible secret in field {k!r} — remove credentials from the log"
            )
    return errors


def append_entry(path, entry):
    errors = validate_entry(entry)
    if errors:
        raise ValueError("; ".join(errors))
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def load_log(path) -> list[dict]:
    rows = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"line {i}: invalid JSON: {exc}") from exc
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="validate a log file")
    p_val.add_argument("log")

    p_add = sub.add_parser("add", help="append one entry")
    p_add.add_argument("log")
    p_add.add_argument("--step", required=True)
    p_add.add_argument("--proof-stage", required=True, choices=sorted(PROOF_STAGES))
    p_add.add_argument("--action", required=True)
    p_add.add_argument("--observed", default=None)
    p_add.add_argument("--expected", default=None)
    p_add.add_argument("--verdict", default="unverified", choices=sorted(VERDICTS))
    p_add.add_argument("--artifact", default=None)
    p_add.add_argument("--board", default=None)
    p_add.add_argument("--firmware", default=None)
    p_add.add_argument("--server-digest", default=None)

    args = ap.parse_args(argv)
    if args.cmd == "validate":
        try:
            rows = load_log(args.log)
        except (ValueError, FileNotFoundError) as exc:
            print(f"INVALID: {exc}", file=sys.stderr)
            return 1
        bad = 0
        for i, row in enumerate(rows, 1):
            errs = validate_entry(row)
            if errs:
                bad += 1
                print(f"line {i}: {'; '.join(errs)}", file=sys.stderr)
        if bad:
            return 1
        print(f"OK: {len(rows)} entries valid")
        return 0

    entry = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "step": args.step,
        "proof_stage": args.proof_stage,
        "board": args.board,
        "firmware": args.firmware,
        "server_digest": args.server_digest,
        "action": args.action,
        "observed": args.observed,
        "expected": args.expected,
        "verdict": args.verdict,
        "artifact": args.artifact,
    }
    try:
        append_entry(args.log, entry)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print("appended")
    return 0


if __name__ == "__main__":
    sys.exit(main())
