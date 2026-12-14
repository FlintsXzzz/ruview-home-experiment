# Next todo (current — supersedes all earlier blocks)

Action: DIY node-1 bring-up per docs/diy-build.md — obtain 1× ESP32-S3-
DevKitC-1 8 MB (recommended buy: 2 boards, docs/budget.md), flash RuView
release bundle, provision with password-file, run receiver + poke
against the home 2.4 GHz router.
Owner: user (physical hardware). Host tooling is complete.
Expected evidence: receiver stats sustained ~20 fps for 60 s (preliminary
smoke), then `evaluate_g1.py --min-windows 60` over 10 min for gate G1;
log via evidence_log.py (proof_stage target), artifact in
.arduino/evidence/target/. Tracked as GitHub issue #2.
Gate: G1 in PLAN.md. On failure: record exact symptoms, one variable at
a time (diy-build troubleshooting); 2 bounded iterations, then pivot
runbook. Docker dashboard half of Step 0 remains blocked/optional
(no container runtime on host) and does not block this path.
Status: open — awaiting hardware
