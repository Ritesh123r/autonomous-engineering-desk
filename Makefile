PY     ?= python3
# Interpreter that has Playwright + Chromium (see scripts/setup_e2e.sh), e.g. make e2e E2E_PY=.venv-e2e/bin/python
E2E_PY ?= python3
# ruff from PATH if present, otherwise as a module of $(PY) (pip install ruff)
RUFF   ?= $(shell command -v ruff 2>/dev/null || echo "$(PY) -m ruff")

.PHONY: help run test e2e e2e-setup lint fmt eval check demo demo-video reset clean

help:            ## list commands
	@grep -E '^[a-z0-9-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-11s %s\n", $$1, $$2}'

run:             ## start the UI/API on http://127.0.0.1:8010 (DESK_PORT to change)
	$(PY) -m desk serve

test:            ## stdlib unit + API tests (~25s: reproductions run 3x)
	$(PY) -m unittest discover -s tests -t . -v

e2e-setup:       ## create .venv-e2e with Playwright + Chromium
	./scripts/setup_e2e.sh

e2e:             ## browser E2E tests (E2E_PY must have Playwright; see e2e-setup)
	$(E2E_PY) -m unittest tests.e2e.test_ui -v

lint:            ## ruff check + format check (pip install ruff)
	$(RUFF) check desk tests && $(RUFF) format --check desk tests

fmt:             ## auto-fix lint and format
	$(RUFF) check --fix desk tests && $(RUFF) format desk tests

eval:            ## scenario evals + scorecard (fails below evals/baseline.json)
	$(PY) -m desk eval

check: lint test eval  ## everything CI runs except E2E

demo:            ## run every scenario from the CLI (seed adds ~13 varied requests)
	@for s in dashboard_bug calling_policy productivity conflict failed_patch seed; do $(PY) -m desk demo $$s; done

demo-video:      ## record docs/demo/walkthrough.mp4 (needs Playwright in E2E_PY)
	$(E2E_PY) scripts/record_demo.py

reset:           ## delete local event data (data/desk.db)
	$(PY) -m desk reset

clean:           ## remove caches and test artefacts
	find . -path ./.venv -prune -o -path './.venv-*' -prune -o \( -name __pycache__ -o -name .ruff_cache -o -name .pytest_cache \) -prune -exec rm -rf {} +
	find . -name .DS_Store -not -path './.venv*' -delete
