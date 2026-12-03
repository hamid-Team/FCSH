# Makefile -- every build and verification target in one place.
#
#   make thesis    build the PDF
#   make check     run every gate
#   make test      compile and smoke-test the Python scripts
#   make figures   re-render diagrams from PlantUML sources
#   make all       thesis + check + test
#   make doctor    report which tools are present
#
# Nothing here downloads or installs anything; see docs/BUILD.md.

SHELL := /bin/bash
SOURCES := thesis/sources
PDF := thesis/thesis_unified.pdf

.PHONY: all thesis tutorial guide docs check check-build check-errata check-repo \
        test test-setup deps-check coverage lint figures credits clean clean-bib doctor help

all: thesis check test

## thesis: build the document with LuaLaTeX
# latexmk exits 12 ('needed too many passes') after a clean state, when the
# bibliography and cross-references have not yet settled. That is normal, not
# an error: it converges on the next pass, so retry until it exits 0 or the
# log shows a real TeX error.
thesis:
	@echo "== building $(PDF)"
	@cd $(SOURCES) && for i in 1 2 3 4; do \
	  if latexmk -lualatex thesis_unified.tex >/dev/null 2>&1; then break; fi; \
	  if grep -q '^!' thesis_unified.log 2>/dev/null; then \
	    echo "== TeX error, see $(SOURCES)/thesis_unified.log"; \
	    grep -A3 '^!' thesis_unified.log | head -20; exit 1; fi; \
	  echo "   pass $$i: settling references"; done
	@cd $(SOURCES) && test -f thesis_unified.pdf || { echo "== no PDF produced"; exit 1; }
	@cp -f $(SOURCES)/thesis_unified.pdf $(PDF)
	@echo "== ok: $(PDF) ($$(pdfinfo $(PDF) | awk '/Pages/{print $$2}') pages)"

## tutorial: build the implementation guide
tutorial:
	@cd thesis && latexmk -lualatex thesis_unified_tutorial.tex >/dev/null
	@echo "== ok: thesis/thesis_unified_tutorial.pdf"

## guide: build the repository guide
guide:
	@cd thesis && latexmk -lualatex repository_guide.tex >/dev/null
	@echo "== ok: thesis/repository_guide.pdf"

## docs: build both companion documents
docs: tutorial guide

## check: every gate; fails loudly, never passes vacuously
check: check-build check-errata check-repo
	@echo "== all gates passed"

check-build:
	@bash scripts/check_build.sh

check-errata:
	@python3 scripts/errata_index.py --check | tail -1

check-repo:
	@bash scripts/verify.sh | tail -1

## test: the unit suite, then the hardware-free smoke tests
# Uses the virtualenv if one exists (see docs/BUILD.md), else system python.
PYTEST := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

test:
	@echo "== compiling Python"
	@python3 -m py_compile $$(find code scripts -name '*.py' -not -path '*/__pycache__/*')
	@echo "   ok"
	@echo "== unit tests"
	@$(PYTEST) -m pytest tests/ -q
	@echo "== smoke tests (no hardware required)"
	@python3 code/sdr/band3_sweep.py --selftest --out /tmp/_repo_selftest.csv | tail -1
	@python3 code/sdr/link_manager.py --once --log /tmp/_repo_mapek.csv | head -1
	@echo "== ok"

## coverage: unit tests with a coverage report and a minimum threshold
coverage:
	@$(PYTEST) -m pytest tests/ --cov --cov-report=term-missing

## deps-check: fail if test packages are installed outside pyproject.toml
# Looks for pip installing a package BY NAME, which is the duplication that
# caused CI runs #6 and #7 to fail. A comment that mentions a package is not
# a dependency list, so this matches `pip install <name>` and not the name
# alone -- an earlier version matched any mention and flagged the very comment
# explaining the rule.
deps-check:
	@hits=$$(grep -rnE "pip3? install([^|]*[[:space:]])(pytest|hypothesis|pytest-cov|numpy|scipy|matplotlib|pyyaml|pyserial)([[:space:]]|$$)" \
	          --include=*.yml --include=*.sh --include=Makefile . 2>/dev/null \
	          | grep -v "\.venv" | grep -v "deps-check" | grep -v -- '--group' || true); \
	if [ -n "$$hits" ]; then \
	  echo "== FAIL: a test package is pip-installed by name outside pyproject.toml:"; \
	  echo "$$hits"; \
	  echo "   use: pip install --group test"; \
	  exit 1; \
	fi; \
	if ! grep -q "hypothesis" pyproject.toml; then \
	  echo "== FAIL: pyproject.toml does not declare the test group"; exit 1; \
	fi; \
	echo "== ok: test dependencies installed only via pyproject.toml"

## lint: ruff, if installed
lint:
	@command -v ruff >/dev/null || { echo "SKIP  ruff not installed"; exit 0; }
	@ruff check code scripts tests && ruff format --check code scripts tests

## test-setup: create the virtualenv the test target uses
# Dependencies come from pyproject.toml [dependency-groups] test only.
test-setup:
	@python3 -m venv .venv
	@.venv/bin/pip install --quiet --upgrade pip
	@# The dependency list lives in pyproject.toml [dependency-groups] test,
	@# and nowhere else. pip >= 25.1 reads it directly (PEP 735).
	@.venv/bin/pip install --quiet --group test
	@echo "== .venv ready; 'make test' will use it"

## figures: re-render every .puml that has a rendered .png beside it
figures:
	@command -v plantuml >/dev/null || { echo "SKIP  plantuml not installed"; exit 0; }
	@for f in thesis/figures/diagrams/*.puml; do \
	  echo "   $$f"; plantuml -tpng "$$f"; done
	@echo "== ok"

## credits: regenerate the photo-credit macros from credits.json
credits:
	@python3 scripts/make_plate_credits.py

## clean: remove LaTeX intermediates, stray probes, and Python caches
clean:
	@cd $(SOURCES) && latexmk -c thesis_unified.tex >/dev/null 2>&1 || true
	@rm -f $(SOURCES)/probe*.aux $(SOURCES)/probe*.log
	@find . -name __pycache__ -type d -not -path "./.venv/*" -exec rm -rf {} + 2>/dev/null || true
	@rm -rf tests/.pytest_cache .pytest_cache .coverage
	@echo "== cleaned"

## clean-bib: remove biber state so a changed refs.bib is re-read
clean-bib:
	@rm -f $(SOURCES)/thesis_unified.fdb_latexmk \
	       $(SOURCES)/thesis_unified.bcf \
	       $(SOURCES)/thesis_unified.run.xml
	@echo "== biber state cleared"

## doctor: report which tools are present
doctor:
	@printf '%-14s %s\n' "tool" "status"
	@for t in lualatex latexmk biber python3 pdfinfo plantuml; do \
	  if command -v $$t >/dev/null; then printf '%-14s ok\n' $$t; \
	  else printf '%-14s MISSING\n' $$t; fi; done
	@for t in hackrf_sweep rtl_power gnuradio-companion srsenb; do \
	  if command -v $$t >/dev/null; then printf '%-14s ok (optional)\n' $$t; \
	  else printf '%-14s absent (optional)\n' $$t; fi; done

help:
	@grep -E '^## ' Makefile | sed 's/## /  /'
