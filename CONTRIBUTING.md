# Contributing

Small repo, strict evidence culture. The rules that keep it trustworthy:

## Pull requests

`main` is PR-only: open a pull request instead of pushing directly.

- The solo maintainer may self-merge their own PRs with 0 approvals.
- Direct pushes are reserved for documented exceptions (none currently).
- Loop/harness passes: open one PR per batch rather than committing
  results straight to `main`.

## Run the checks (must pass before any PR)

```bash
make test        # stdlib unittest suite (synthetic fixtures only)
make validate    # evidence-log schema + secret-pattern validation
```

No third-party dependencies for core tooling: Python 3.10+ stdlib only.
(Sole exception: `scripts/mqtt_to_jsonl.py` needs `paho-mqtt` — see
`requirements.txt`; never import it from core scripts.)
Tests use synthetic fixtures — they prove evaluator arithmetic, never
sensor behavior. Never commit synthetic output as evidence.

## Evidence rules

- Every physical claim needs an artifact in `.arduino/evidence/` with a
  proof stage (`host` < `target` < `system` < `deployment`) — see PLAN.md.
- Append to `.arduino/experiment-log.jsonl` via
  `scripts/evidence_log.py add` (it validates schema + secrets).
- Tag capability claims with the evidence tiers from README
  ([measured]/[heuristic]/[benchmark]/[synthetic]/[stub]).

## Hardware changes

- One causal change per iteration (one node, one firmware, one placement).
- Flash ONE node first; capture the fps gate before touching the mesh.
- Never commit passwords, tokens, `secrets.yaml`, or router credentials.

## Style

- Python: stdlib only, argparse CLIs with `--help`, docstrings with usage.
- Markdown: short lines, tables over prose, cite upstream URLs + dates.
- Commits: imperative subject, body explains *why* (what gate/risk it moves).

## Releasing

1. Bump `version` in `pyproject.toml` **and** `CITATION.cff` to the same
   version; add a CHANGELOG entry for it under Unreleased → move to its
   own dated section.
2. `make check` green locally.
3. Tag `vX.Y.Z` (CI `tag-version` job asserts tag == pyproject version)
   and publish GitHub Release notes from the changelog section.
