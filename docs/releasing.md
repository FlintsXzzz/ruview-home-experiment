# Releasing

The repo is PR-only (`main` is protected): every change lands through a pull
request with the `tests`, `lint`, `coverage` and `build` jobs green.

## Checklist

1. **Version** - bump it in both places that carry it:
   - `pyproject.toml` → `[project] version`
   - `CITATION.cff` → `version` (and `date-released`)
2. **Changelog** - move the `[Unreleased]` section of `CHANGELOG.md` under a
   `## [X.Y.Z] - YYYY-MM-DD` heading. Keep the entries factual and grouped
   (Added / Fixed / Changed / Tests).
3. **Verify locally**:
   ```bash
   python -m unittest discover -s tests
   python scripts/check_links.py .
   python scripts/evidence_log.py validate .arduino/experiment-log.jsonl
   python scripts/bench.py --seconds 2
   ```
4. **PR + merge** - open `release/vX.Y.Z`, let CI pass, merge.
5. **Tag** - the `tag-version` CI job asserts the tag matches `pyproject`:
   ```bash
   git checkout main && git pull
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```
6. **GitHub release**:
   ```bash
   gh release create vX.Y.Z --target main \
     --title "vX.Y.Z - <theme>" --notes-file <notes.md>
   ```
7. **PyPI (optional, needs your own credentials)**:
   ```bash
   python -m build
   python -m twine check dist/*
   python -m twine upload dist/*     # your API token, never committed
   ```

## What a release must never claim

A release is packaging, not evidence. Do not upgrade an evidence tier in the
notes: `[synthetic]` fixtures stay synthetic, and only `[measured]` artifacts
from the gates can be described as measured.
