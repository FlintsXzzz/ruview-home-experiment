.PHONY: test validate check smoke help

test:
	python3 -m unittest discover -s tests -v

validate:
	python3 scripts/evidence_log.py validate .arduino/experiment-log.jsonl
	python3 scripts/check_links.py .

smoke:
	python3 scripts/smoke.py

check: test validate smoke

help:
	@echo "make test      - unittest suite (synthetic fixtures)"
	@echo "make validate  - evidence log schema + markdown link check (inline links; backticked paths not checked)"
	@echo "make smoke     - synthetic end-to-end demo of the gate pipeline"
	@echo "make check     - test + validate"
