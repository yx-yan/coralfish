#!/usr/bin/env bash
# Everything CI runs, locally. Usage: scripts/check.sh [--e2e]
set -euo pipefail
cd "$(dirname "$0")/.."

(cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/python -m pytest -q)
(cd frontend && npm run lint && npm run typecheck && npm run format:check && npm test && npm run build)
if [ "${1:-}" = "--e2e" ]; then
  (cd frontend && npm run test:e2e)
fi
echo "All checks passed."
