#!/usr/bin/env bash
# Create an isolated virtualenv for the browser E2E tests and the demo recorder.
# Usage: scripts/setup_e2e.sh            (then: make e2e E2E_PY=.venv-e2e/bin/python)
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
VENV="${VENV:-.venv-e2e}"
"$PY" -m venv "$VENV"
"$VENV/bin/python" -m pip install --quiet --upgrade pip
"$VENV/bin/python" -m pip install --quiet playwright
"$VENV/bin/python" -m playwright install chromium
echo "Ready. Run: make e2e E2E_PY=$VENV/bin/python"
