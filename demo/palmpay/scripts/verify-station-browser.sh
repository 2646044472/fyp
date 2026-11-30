#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python_bin="${PALMPAY_INTEGRATION_PYTHON:-.venv-integration/bin/python}"
mkdir -p test-results
ready_file="test-results/station-browser-ready-$$.json"
"$python_bin" tests/integration/serve_station.py --port 8769 > "$ready_file" &
station_pid=$!
cleanup() {
  kill -TERM "$station_pid" 2>/dev/null || true
  wait "$station_pid" 2>/dev/null || true
}
trap cleanup EXIT INT TERM
for attempt in $(seq 1 100); do
  if ! kill -0 "$station_pid" 2>/dev/null; then
    echo 'Synthetic station stack exited before readiness.' >&2
    exit 1
  fi
  if "$python_bin" -c 'import json,sys; assert json.load(open(sys.argv[1]))["status"]=="ready"' "$ready_file" 2>/dev/null; then
    break
  fi
  sleep .2
done
export PALMPAY_SMOKE_OPERATOR_KEY
PALMPAY_SMOKE_OPERATOR_KEY="$("$python_bin" -c 'import json,sys; print(json.load(open(sys.argv[1]))["operator_key"])' "$ready_file")"
node tests/integration/station-browser.cjs http://127.0.0.1:8769
