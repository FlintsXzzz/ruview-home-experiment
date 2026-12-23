"""``wraith --doctor``: report what this machine can and cannot sense.

Never raises: every probe is wrapped, so the command is safe on an unknown OS
with missing tools. Exit code is 0 when at least one real (non-simulator)
capture backend is usable, 2 otherwise.
"""

from __future__ import annotations

import os
import sys
from typing import List, Tuple

from . import __version__

Check = Tuple[str, str, str]  # (name, status, detail)

OK, WARN, FAIL = "ok", "warn", "fail"


def diagnose(probe_network: bool = True) -> List[Check]:
    out: List[Check] = []
    v = sys.version_info
    out.append(("python", OK if v >= (3, 8) else FAIL,
                f"{v.major}.{v.minor}.{v.micro} at {sys.executable}"))
    out.append(("platform", OK, sys.platform))
    out.append(("version", OK, __version__))

    web = os.path.join(os.path.dirname(__file__), "web", "index.html")
    out.append(("dashboard", OK if os.path.exists(web) else FAIL,
                web if os.path.exists(web) else f"missing: {web}"))

    cwd = os.getcwd()
    out.append(("log directory", OK if os.access(cwd, os.W_OK) else WARN,
                f"{cwd} ({'writable' if os.access(cwd, os.W_OK) else 'read-only'})"))

    try:
        from .capture.ruview_csi import probe as probe_ruview
        rv = probe_ruview()
        out.append(("RuView CSI core", OK if rv.installed else WARN,
                    (f"v{rv.version} ({', '.join(rv.extractors) or 'no extractors'})"
                     if rv.installed else "not installed (optional)")))
    except Exception as e:  # pragma: no cover - defensive
        out.append(("RuView CSI core", WARN, f"probe failed: {e}"))

    if probe_network:
        from .capture import select_backend
        for kind in ("linux", "macos", "windows", "ping", "udp", "simulate"):
            try:
                b = select_backend(kind=kind, udp_port=0)
                out.append((f"backend:{kind}", OK, b.description))
                try:
                    b.close()
                except Exception:
                    pass
            except Exception as e:
                out.append((f"backend:{kind}", WARN, str(e).split(":")[0]))
    return out


def _icons() -> dict:
    """Unicode glyphs when the console can encode them, ASCII otherwise."""
    glyphs = {OK: "✓", WARN: "!", FAIL: "✗"}
    enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        "".join(glyphs.values()).encode(enc)
        return glyphs
    except (UnicodeEncodeError, LookupError):
        return {OK: "+", WARN: "!", FAIL: "x"}


def main(argv=None) -> int:
    checks = diagnose()
    width = max(len(c[0]) for c in checks)
    icon = _icons()
    print()
    for name, status, detail in checks:
        print(f"  {icon.get(status, '?')} {name:<{width}}  {detail}")
    real = [c for c in checks
            if c[0].startswith("backend:") and c[0] != "backend:simulate"
            and c[1] == OK]
    print()
    if not real:
        print("  no real capture backend available; use --simulate to preview")
        return 2
    print("  ready")
    return 0
