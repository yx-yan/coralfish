#!/usr/bin/env bash
# Write a new migration from the difference between the models and the latest migration.
#   scripts/new_migration.sh "add a column to tasks"
# It upgrades a throwaway database to the latest revision and lets Alembic compare it with the
# models, so your own data is never touched. Review the generated file before committing it.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 \"what the migration changes\""; exit 1; }
cd "$(dirname "$0")/../backend"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT
RESEARCHOS_DATA_DIR="$tmp" .venv/bin/alembic upgrade head
next=$(printf "%04d" $(( $(ls app/migrations/versions | grep -c '^[0-9]\{4\}_') + 1 )))
RESEARCHOS_DATA_DIR="$tmp" .venv/bin/alembic revision --autogenerate --rev-id "$next" -m "$1"
.venv/bin/ruff format app/migrations/versions >/dev/null
echo "Review backend/app/migrations/versions/${next}_*.py, then run the tests (test_migration.py checks it)."
