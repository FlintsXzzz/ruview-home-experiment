# Goal — RuView home experiment

Target: determine whether RuView coarse presence (and possibly breathing)
works in one specific home room, measured against proposed pass criteria.
Full plan: ../PLAN.md. Research basis: RuView claims deep-research (2026-12-14),
summarized in ../README.md.

Success criteria (proposed, not vendor claims):
- G1: all nodes sustain ≥15 Hz CSI for 10 min, no stalls.
- G2: empty room "present" <20% of 10 min; ≥9/10 walk-in/out detected.
- G3: breathing MAE ≤2 brpm vs paced 12/min and 18/min, single still occupant.
- G2c (control): ESPectre motion timeline recorded for the same G2 trials;
  RuView presence judged against it, not in isolation (PLAN.md Step 4b).

Non-goals: pose accuracy, heart-rate accuracy, sleep staging/apnea,
person counting, Matter/Apple Home, production/safety/medical use.
Safety constraints: USB power only; no real fall tests; household informed
that through-wall occupancy sensing is running; server HTTP loopback-only,
UDP allowlist CIDR, token required; no passwords/tokens in logs.
Stop conditions: G1 unmet after 2 bounded iterations on one node; or any
board overheating (unplug, stop).
Rollback: unplug nodes, stop containers; boards are new, nothing to restore.
