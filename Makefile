# Cross-build the Core #65 experiment. See README.md for prerequisites.
# Mega-DOS contributors and OpenAI Codex. MIT, see LICENSE.
MD_CORE ?= ../Core
PYTHON ?= python3
export MD_CORE

.PHONY: build test
build:
	$(PYTHON) -B experiments/cc65/build.py

test:
	$(PYTHON) -B experiments/cc65/test_build.py

.PHONY: assembler test-assembler
assembler:
	$(PYTHON) -B experiments/as/build_as.py

test-assembler:
	$(PYTHON) -B experiments/as/test_as.py
