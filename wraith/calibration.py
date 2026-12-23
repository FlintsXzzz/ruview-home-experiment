"""Persist and restore per-link calibration.

Calibration (the quiet-room baseline and the per-link noise floor) normally
takes ~30 s at every start. Saving it lets repeat runs and long-lived
deployments skip that: load the file, and each access point picks up where it
left off. Files are plain JSON so they can be inspected, edited, or checked in
as a lab fixture.

The format is intentionally tiny::

    {"version": 1, "saved_at": 1712345678.0,
     "links": {"AA:BB:CC:DD:EE:FF": {"baseline": -57.2, "noise_floor": 1.4}}}

Anything unreadable or from an unknown version is ignored (returns ``{}``) so a
stale or corrupt file can never stop sensing.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Dict, Optional

_VERSION = 1


def save_calibration(path: str, links: Dict[str, dict],
                     meta: Optional[dict] = None) -> bool:
    """Atomically write ``{bssid: {baseline, noise_floor}}`` to *path*.

    Returns True on success. A write failure (read-only disk, vanished
    directory) is reported, never raised: calibration persistence is a
    convenience, not a sensing dependency.
    """
    payload = {
        "version": _VERSION,
        "saved_at": time.time(),
        "links": {
            str(b).upper(): {
                "baseline": float(v.get("baseline", 0.0)),
                "noise_floor": max(0.0, float(v.get("noise_floor", 0.0))),
            }
            for b, v in (links or {}).items()
        },
    }
    if meta:
        payload["meta"] = dict(meta)

    directory = os.path.dirname(os.path.abspath(path))
    fd = None
    tmp = None
    try:
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".wraith-cal-", dir=directory,
                                  text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            fd = None  # fdopen owns it now
            json.dump(payload, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
        tmp = None
        return True
    except (OSError, TypeError, ValueError):
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def load_calibration(path: str) -> Dict[str, dict]:
    """Return ``{bssid: {baseline, noise_floor}}`` from *path*.

    Empty dict on a missing/corrupt/foreign file; never raises.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict) or payload.get("version") != _VERSION:
        return {}
    out: Dict[str, dict] = {}
    for bssid, entry in (payload.get("links") or {}).items():
        if not isinstance(entry, dict):
            continue
        try:
            out[str(bssid).upper()] = {
                "baseline": float(entry.get("baseline", 0.0)),
                "noise_floor": max(0.0, float(entry.get("noise_floor", 0.0))),
            }
        except (TypeError, ValueError):
            continue
    return out
