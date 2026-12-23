"""Multi-AP fusion and coarse bearing.

RuView's README calls out using "your neighbors' routers as free radar
illuminators." We lean into that: every visible access point is an independent
illuminator. We fuse their per-link motion energies into one robust room-energy
value, and - when several APs are visible - estimate a *coarse* sector for
where the motion is strongest.

Fusion policy: the strongest trustworthy illuminator drives the room value
(``max``). Motion perturbs the link(s) whose path a moving body actually
crosses - not every visible AP - so averaging would let quiet or frozen links
dilute a real signal. Links that have not updated recently (a vanished AP, a
MAC-randomised ghost) are excluded entirely so they cannot pin the room in
MOTION forever. When no link is reliable yet (warm-up) the best available
energy is used rather than reporting nothing.

The bearing is intentionally labelled coarse/experimental: with RSSI and APs at
unknown physical positions we can only say "more perturbation is showing up on
this subset of links," mapped to left / center / right style sectors by the
order APs were discovered. It is a genuine relative cue, not a calibrated angle.
"""

from __future__ import annotations

import time
from typing import Dict, List, Optional, Tuple

from .dsp import LinkStats

#: A link with no update for this long is treated as gone for fusion purposes.
STALE_AFTER = 90.0


def _fresh(st: LinkStats, now: float, stale_after: float) -> bool:
    # last_seen == 0 means "never stamped" (e.g. a hand-built LinkStats in a
    # test); trust it rather than silently dropping it.
    return (now - st.last_seen) <= stale_after if st.last_seen else True


def fuse_energy(links: Dict[str, LinkStats], now: Optional[float] = None,
                stale_after: float = STALE_AFTER) -> Tuple[float, int]:
    """Fuse per-link motion energy into one room-energy value (~0..1).

    Returns (fused_energy in ~0..1, n_reliable_links). Stale and barely-seen
    links are excluded from both.
    """
    now = time.time() if now is None else now
    eligible = [s for s in links.values()
                if s.samples >= 5 and _fresh(s, now, stale_after)]
    if not eligible:
        return 0.0, 0

    # A link whose value comes from a periodic scan cache (neighbour APs on
    # Windows/macOS/Linux) jumps in steps; the DSP reads each jump as a huge
    # perturbation. Measured on Windows: 95.8% false "present" with cached
    # neighbours vs 1.2% with the live connected AP alone. Use live links to
    # drive the room value whenever any exist; cached links still count for
    # direction.
    live = [s for s in eligible if not s.cached]
    source = live or eligible

    # Prefer coherence-gated links; fall back to any warm link so a cold start
    # still reports something.
    pool = [s for s in source if s.reliable] or source
    fused = max(s.energy for s in pool)

    n_reliable = sum(1 for s in eligible if s.reliable)
    return fused, n_reliable


def sector_energies(links: Dict[str, LinkStats], order: List[str],
                    sectors: int = 3, now: Optional[float] = None,
                    stale_after: float = STALE_AFTER) -> List[float]:
    """Split discovered APs into N ordered sectors and average motion energy
    in each. With the default 3 sectors this reads as left / center / right."""
    now = time.time() if now is None else now
    out = [0.0] * sectors
    counts = [0] * sectors
    n = len(order)
    if n == 0:
        return out
    for i, bssid in enumerate(order):
        st = links.get(bssid)
        if not st or not _fresh(st, now, stale_after):
            continue
        sec = min(sectors - 1, int(i * sectors / max(1, n)))
        out[sec] += st.energy
        counts[sec] += 1
    return [out[i] / counts[i] if counts[i] else 0.0 for i in range(sectors)]


def dominant_sector(sector_e: List[float]) -> Tuple[int, float]:
    if not sector_e:
        return -1, 0.0
    idx = max(range(len(sector_e)), key=lambda i: sector_e[i])
    total = sum(sector_e) or 1.0
    confidence = sector_e[idx] / total
    return idx, confidence
