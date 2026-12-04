#!/usr/bin/env bash
# One-time local setup: Python virtualenv for the backend, npm packages for the frontend.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"
"$PY" -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ is required"'

echo "==> backend ($("$PY" --version))"
"$PY" -m venv backend/.venv
backend/.venv/bin/pip install -q --upgrade pip
backend/.venv/bin/pip install -q -r backend/requirements-dev.lock

echo "==> frontend (node $(node --version))"
(cd frontend && npm ci --no-audit --no-fund)

[ -f .env ] || { cp .env.example .env; echo "==> created .env from .env.example (Mock mode, no keys)"; }
echo "Done. Start with: scripts/dev.sh"
