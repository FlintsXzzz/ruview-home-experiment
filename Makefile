.PHONY: test validate check smoke plan help

test:
	python3 -m unittest discover -s tests -v

validate:
	python3 scripts/evidence_log.py validate .arduino/experiment-log.jsonl
	python3 scripts/check_links.py .

smoke:
	python3 scripts/smoke.py

check: test validate smoke

plan:
	@python3 scripts/segments.py --cues
	@echo
	@echo "write the pre-registered files before capture:"
	@echo "  python3 scripts/trials.py --protocol walk10 --start now --out trials.json"
	@echo "  python3 scripts/trials.py --perturb-out perturb.json --start now"

help:
	@echo "make test      - unittest suite (synthetic fixtures)"
	@echo "make validate  - evidence log schema + markdown link check (inline links; backticked paths not checked)"
	@echo "make smoke     - synthetic end-to-end demo of the gate pipeline"
	@echo "make plan      - print the G3 pacing cue schedule + pre-registration commands"
	@echo "make check     - test + validate"
