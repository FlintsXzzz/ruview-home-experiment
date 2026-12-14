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
Status: open
