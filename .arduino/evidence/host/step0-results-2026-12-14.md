# Step 0 host demo — results (2026-12-14)

Proof stage: **host** (no sensor hardware involved anywhere below).

## 1. Docker dashboard demo — BLOCKED

- `docker` and `podman`/`nerdctl` are not installed on this host
  (`fork/exec docker: no such file or directory`); port 3000 is free.
- Dashboard therefore **not verified**. G0's dashboard half remains open
  until Docker is installed (Docker Desktop on the Windows host, or a
  local dockerd) and the demo container is run.

## 2. Deterministic pipeline replay (verify.py) — PASS

Sparse clone of upstream (`--filter=blob:none --sparse`, `archive/v1` only),
run in a venv with numpy 2.5.5 / scipy 1.18.1:

```
[3/4] SHA-256 HASH COMPARISON
    Computed: f8e76f21a0f9852b70b6d9dd5318239f6b20cbcb4cdd995863263cecdc446f7a
    Expected: f8e76f21a0f9852b70b6d9dd5318239f6b20cbcb4cdd995863263cecdc446f7a
    Status:   MATCH (bit-exact)
VERDICT: PASS
```

Proves: same deterministic signal-processing code runs bit-exact on the
reference signal. Does **not** prove sensing accuracy on real CSI.

## 3. PyPI wheel synthetic smoke — PASS (synthetic only)

- Installed `ruview==2.0.0` (+ `wifi-densepose==2.0.0`, same wheel) into
  `/tmp/opencode/ruview-venv`.
- Fed `BreathingExtractor.esp32_default()` (56 subcarriers, 100 Hz) a
  synthetic amplitude-residual stream: 0.2 Hz sinusoid (12 breaths/min)
  + Gaussian noise (σ=0.05), per-subcarrier random phases, 35 s.
- Result: `VitalEstimate(value_bpm=12.00, confidence≈0.9996, status=Valid)`.

Planted-frequency recovery on a well-posed synthetic signal only.
No real CSI, room, or hardware was involved.

## Gate G0 disposition

PLAN G0 = dashboard loads + verify PASS. Verify-half: **pass**.
Docker/dashboard-half: **blocked (no container runtime on host)**.
Next todo updated accordingly in `.arduino/next-todo.md`.
