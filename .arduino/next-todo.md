# Next todo

Action: Run Step 0 host demo — pull ruvnet/wifi-densepose image, run with a
generated RUVIEW_API_TOKEN, load http://localhost:3000; in a repo clone run
`python archive/v1/data/proof/verify.py`.
Owner: user (host machine). No hardware prerequisites.
Expected evidence: dashboard loads (screenshot or note), verify.py prints
VERDICT: PASS, `docker images --digests` output recorded.
Proof stage: host only — proves server/dashboard path, NOT sensing.
Gate: G0 in PLAN.md. On failure: record exact Docker error; do not order
boards until G0 passes.
Note: host harness implemented (scripts/ + config/gates.json + unittest
suite, synthetic fixtures only). G2/G3 evaluators and the log validator are
ready before any hardware exists; CI runs the suite on push.

Update 2026-12-14 — Step 0 partially run:
- verify.py deterministic replay: PASS (bit-exact, evidence/host/step0-results-2026-12-14.md)
- Wheel synthetic breathing smoke (planted 12 BPM -> 12.00 Valid): PASS, synthetic only
- Docker dashboard: BLOCKED — no container runtime on this host
Next action: DIY path supersedes Docker for the first node (user
direction 2026-12-14): obtain 1× ESP32-S3-DevKitC-1 8MB, flash RuView
release bundle, provision with password-file, run scripts/csi_receiver.py
+ csi_poke.py against the home 2.4 GHz router (docs/diy-build.md).
Physical gate: node-1 CSI fps sustained ~20 Hz for 60 s (receiver stats).
Docker dashboard check remains optional/blocked.
Status: blocked (docker absent)
