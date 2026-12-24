PYTHON ?= python3

.PHONY: help test lint compile build smoke

help:
	@echo "make test     - run the unit tests"
	@echo "make lint     - ruff + shell syntax checks"
	@echo "make compile  - byte-compile every entry point"
	@echo "make build    - build the wheel and sdist"
	@echo "make smoke    - list/dry-run the experiment tables"

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check stateact tests
	bash -n scripts/submit_library.sh scripts/pbs/*.pbs

compile:
	$(PYTHON) -m compileall -q stateact benchmarks examples

build:
	$(PYTHON) -m build

smoke:
	$(PYTHON) benchmarks/run.py --help
