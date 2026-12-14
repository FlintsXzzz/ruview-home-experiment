.PHONY: test validate check help

test:
	python3 -m unittest discover -s tests -v

validate:
	python3 scripts/evidence_log.py validate .arduino/experiment-log.jsonl

check: test validate

help:
	@echo "make test      - unittest suite (synthetic fixtures)"
	@echo "make validate  - evidence log schema + secret scan"
	@echo "make check     - both"
