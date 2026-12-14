#!/usr/bin/env python3
"""Check that relative links in Markdown files resolve to real files.

Scans every *.md under the given root (skipping .git), extracts inline
links and <img src>, ignores external/anchor/mailto targets, and
reports missing relative targets. Exits 1 when anything is broken —
wired into CI so docs can't rot silently.

Usage:
  python3 scripts/check_links.py [ROOT]   (default: repository root)
"""

import argparse
import re
import sys
from pathlib import Path

MD_LINK_RE = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_SRC_RE = re.compile(r'<img[^>]+src="([^"]+)"')
SKIP_PREFIXES = ("http://", "https://", "mailto:", "data:", "#", "//")


def find_links(md_text):
    targets = []
    for m in list(MD_LINK_RE.finditer(md_text)) + list(IMG_SRC_RE.finditer(md_text)):
        raw = m.group(1).strip()
        if raw.startswith(SKIP_PREFIXES):
            continue
        target = raw.split("#", 1)[0].split("?", 1)[0]
        if target and target not in targets:
            targets.append(target)
    return targets


def check(root):
    root = Path(root)
    broken = []
    for md in sorted(root.rglob("*.md")):
        if ".git" in md.parts:
            continue
        for target in find_links(md.read_text(encoding="utf-8", errors="replace")):
            if not (md.parent / target).exists():
                broken.append(f"{md.relative_to(root)}: {target}")
    return broken


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", nargs="?", default=".")
    args = ap.parse_args(argv)
    broken = check(args.root)
    if broken:
        print("broken relative links:")
        for line in broken:
            print(f"  {line}")
        return 1
    print("OK: all relative markdown links resolve")
    return 0


if __name__ == "__main__":
    sys.exit(main())
