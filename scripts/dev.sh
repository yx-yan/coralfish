#!/usr/bin/env bash
# Runs the API on 127.0.0.1:8000 and the Vite dev server on 127.0.0.1:5173 (open the latter).
set -euo pipefail
cd "$(dirname "$0")/.."

(cd backend && .venv/bin/python -m app) &
API=$!
trap 'kill $API 2>/dev/null' EXIT
(cd frontend && npm run dev)
