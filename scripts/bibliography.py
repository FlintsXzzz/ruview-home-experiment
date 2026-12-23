#!/usr/bin/env python3
"""Collect the repo's cited papers into a verified bibliography.

Scans markdown/CFF/YAML for arXiv and DOI links, resolves each one against the
public arXiv and Crossref APIs, and writes a Markdown table plus JSONL. Full
texts are never downloaded or vendored - only metadata and links, so the
artifact respects every paper's license.

The network fetchers are thin; the parsers are pure and unit-tested with
fixture payloads.

Usage:
  python3 scripts/bibliography.py                       # scan . and write docs/research/
  python3 scripts/bibliography.py --offline             # list refs, no network
  python3 scripts/bibliography.py --md out.md --json out.jsonl
"""

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})")
DOI_RE = re.compile(r"(?:doi\.org/|dl\.acm\.org/doi/)(10\.[^\s\)\]\"<>]+)")
NATURE_RE = re.compile(r"nature\.com/articles/([a-z0-9\-]+)")
SKIP_DIRS = {".git", "__pycache__", ".ruff_cache", "build", "dist", "node_modules"}
TEXT_SUFFIXES = {".md", ".cff", ".yml", ".yaml"}

ARXIV_API = "http://export.arxiv.org/api/query?id_list={ids}&max_results={n}"
CROSSREF_API = "https://api.crossref.org/works/{doi}"
USER_AGENT = "wraith-bibliography/0.1 (research metadata collector)"


# --------------------------------------------------------------------------
# extraction (pure)
# --------------------------------------------------------------------------
def canonical_refs(url: str):
    """Yield (kind, id) for a URL: ('arxiv', id) or ('doi', doi)."""
    m = ARXIV_RE.search(url)
    if m:
        yield "arxiv", m.group(1)
    m = DOI_RE.search(url)
    if m:
        yield "doi", m.group(1).rstrip(".,;:)").lower()
    m = NATURE_RE.search(url)
    if m:
        yield "doi", "10.1038/" + m.group(1)


def extract_refs(root: Path):
    """{('arxiv'|'doi', id): {'cited': [file:line, ...]}} from the repo tree."""
    out = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        for i, line in enumerate(lines, 1):
            for url in re.findall(r"https?://[^\s\)\]\"<>]+", line):
                for kind, ident in canonical_refs(url):
                    entry = out.setdefault((kind, ident), {"cited": []})
                    where = f"{rel}:{i}"
                    if where not in entry["cited"]:
                        entry["cited"].append(where)
    return out


# --------------------------------------------------------------------------
# API parsing (pure)
# --------------------------------------------------------------------------
_ATOM = "{http://www.w3.org/2005/Atom}"


def parse_arxiv_feed(xml_text: str) -> dict:
    """arXiv Atom feed -> {id: {title, authors, published, summary}}."""
    out = {}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for entry in root.findall(f"{_ATOM}entry"):
        raw_id = (entry.findtext(f"{_ATOM}id") or "").strip()
        m = ARXIV_RE.search(raw_id)
        if not m:
            continue
        title = " ".join((entry.findtext(f"{_ATOM}title") or "").split())
        summary = " ".join((entry.findtext(f"{_ATOM}summary") or "").split())
        authors = [" ".join((a.findtext(f"{_ATOM}name") or "").split())
                   for a in entry.findall(f"{_ATOM}author")]
        out[m.group(1)] = {
            "title": title,
            "authors": [a for a in authors if a],
            "published": (entry.findtext(f"{_ATOM}published") or "")[:10],
            "summary": summary,
        }
    return out


def parse_crossref(payload: dict) -> dict:
    """Crossref works message -> {title, authors, year, container}."""
    msg = (payload or {}).get("message") or {}
    title = (msg.get("title") or [""])[0]
    authors = []
    for a in msg.get("author") or []:
        name = " ".join(x for x in (a.get("given"), a.get("family")) if x)
        if name:
            authors.append(name)
    parts = (msg.get("issued") or {}).get("date-parts") or [[None]]
    year = parts[0][0] if parts and parts[0] else None
    container = (msg.get("container-title") or [""])[0]
    return {"title": " ".join(title.split()), "authors": authors,
            "year": year, "container": container}


# --------------------------------------------------------------------------
# network (thin)
# --------------------------------------------------------------------------
def _get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_arxiv(ids):
    if not ids:
        return {}
    url = ARXIV_API.format(ids=",".join(sorted(ids)), n=len(ids))
    return parse_arxiv_feed(_get(url).decode("utf-8", "replace"))


def fetch_crossref(dois, pause: float = 0.4):
    out = {}
    for doi in sorted(dois):
        try:
            payload = json.loads(_get(CROSSREF_API.format(
                doi=urllib.parse.quote(doi))).decode("utf-8", "replace"))
            out[doi] = parse_crossref(payload)
        except (OSError, ValueError):
            continue
        time.sleep(pause)
    return out


# --------------------------------------------------------------------------
# rendering (pure)
# --------------------------------------------------------------------------
def _short_authors(authors, limit=3):
    if not authors:
        return "-"
    shown = authors[:limit]
    return ", ".join(shown) + (" et al." if len(authors) > limit else "")


def _md_cell(text):
    return str(text or "-").replace("|", "\\|").replace("\n", " ")


def build_entries(refs, arxiv_meta, crossref_meta):
    """Merge extracted refs with resolved metadata into sorted entries."""
    entries = []
    for (kind, ident), extra in refs.items():
        if kind == "arxiv":
            meta = arxiv_meta.get(ident, {})
            entries.append({
                "kind": "arxiv", "id": ident,
                "title": meta.get("title", ""),
                "authors": meta.get("authors", []),
                "year": (meta.get("published") or "")[:4],
                "venue": "arXiv",
                "url": f"https://arxiv.org/abs/{ident}",
                "cited": extra["cited"],
                "resolved": bool(meta),
            })
        else:
            meta = crossref_meta.get(ident, {})
            entries.append({
                "kind": "doi", "id": ident,
                "title": meta.get("title", ""),
                "authors": meta.get("authors", []),
                "year": str(meta.get("year") or ""),
                "venue": meta.get("container", ""),
                "url": f"https://doi.org/{ident}",
                "cited": extra["cited"],
                "resolved": bool(meta),
            })
    entries.sort(key=lambda e: ((e["year"] or "0"), e["title"].lower()))
    return entries


def render_markdown(entries, resolved_at: str) -> str:
    lines = [
        "# Bibliography",
        "",
        "Every paper cited across this repo, resolved against the public arXiv",
        f"and Crossref APIs on {resolved_at}. Full texts are **not** vendored -",
        "metadata and links only, so each paper's license is respected.",
        "",
        "Regenerate: `python3 scripts/bibliography.py`.",
        "",
        "| Year | Paper | Authors | Where | Cited in |",
        "|---|---|---|---|---|",
    ]
    for e in entries:
        title = _md_cell(e["title"] or "(unresolved metadata)")
        link = f"[{title}]({e['url']})"
        where = _md_cell(e["venue"] or e["kind"])
        cited = ", ".join(f"`{c}`" for c in e["cited"][:3])
        if len(e["cited"]) > 3:
            cited += f" +{len(e['cited']) - 3}"
        year = e["year"] or "-"
        if not e["resolved"]:
            year = f"{year} ⚠"
        lines.append(f"| {year} | {link} | {_md_cell(_short_authors(e['authors']))} "
                     f"| {where} | {cited} |")
    unresolved = [e for e in entries if not e["resolved"]]
    lines += ["", f"{len(entries)} references, {len(unresolved)} unresolved"
              + (" (⚠ - link kept, metadata not found)" if unresolved else "") + ".", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=".")
    ap.add_argument("--md", default="docs/research/bibliography.md")
    ap.add_argument("--json", default="docs/research/bibliography.jsonl")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--resolved-at", default="2026-12-23")
    args = ap.parse_args(argv)

    root = Path(args.root).resolve()
    refs = extract_refs(root)
    if not refs:
        print("error: no arXiv/DOI references found", file=sys.stderr)
        return 2
    arxiv_ids = {i for k, i in refs if k == "arxiv"}
    dois = {i for k, i in refs if k == "doi"}

    arxiv_meta, crossref_meta = {}, {}
    if not args.offline:
        try:
            arxiv_meta = fetch_arxiv(arxiv_ids)
        except OSError as exc:
            print(f"warning: arXiv lookup failed ({exc})", file=sys.stderr)
        crossref_meta = fetch_crossref(dois)

    entries = build_entries(refs, arxiv_meta, crossref_meta)
    md = render_markdown(entries, args.resolved_at)
    Path(args.md).parent.mkdir(parents=True, exist_ok=True)
    Path(args.md).write_text(md + "\n", encoding="utf-8")
    with open(args.json, "w", encoding="utf-8") as f:
        for e in entries:
            f.write(json.dumps(e, sort_keys=True) + "\n")
    resolved = sum(1 for e in entries if e["resolved"])
    print(f"{len(entries)} references ({resolved} resolved) -> {args.md}, {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
