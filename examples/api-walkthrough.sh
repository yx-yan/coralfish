#!/usr/bin/env bash
# Drives the demo workflow through the REST API. Needs a running backend (Mock mode) and jq.
set -euo pipefail
BASE="${BASE:-http://127.0.0.1:8000}"

PID=$(curl -s "$BASE/api/projects" | jq -r '.[0].id')
echo "project: $PID"

curl -s -X POST "$BASE/api/projects/$PID/messages" -H 'Content-Type: application/json' \
  -d '{"content":"Design a reinforcement learning framework for coordinating electric vehicle aggregators to provide grid services.","mode":"goal"}' \
  | jq -r '"workflow: " + .workflow.id'

wait_for_approval() {
  for _ in $(seq 1 60); do
    A=$(curl -s "$BASE/api/projects/$PID/approvals?status=pending" | jq -r '.[0].id // empty')
    [ -n "$A" ] && { echo "$A"; return; }
    sleep 1
  done
  echo "no approval appeared" >&2; exit 1
}

for gate in 1 2; do
  A=$(wait_for_approval)
  curl -s "$BASE/api/projects/$PID/approvals?status=pending" | jq -r '.[0] | "gate '"$gate"': [\(.kind)] \(.title)"'
  curl -s -X POST "$BASE/api/projects/$PID/approvals/$A/decision" -H 'Content-Type: application/json' \
    -d '{"decision":"approve","note":"Approved via API walkthrough."}' >/dev/null
done

for _ in $(seq 1 60); do
  S=$(curl -s "$BASE/api/projects/$PID/workflows" | jq -r '.[0].status')
  [ "$S" = "completed" ] && break
  sleep 1
done
curl -s "$BASE/api/projects/$PID/workflows" | jq -r '.[0] | "status: \(.status), report: \(.report_path)"'
