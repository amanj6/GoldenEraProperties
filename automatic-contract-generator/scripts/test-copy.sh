#!/usr/bin/env bash
# The local TEST COPY of the app: its own data folder, a test admin account and synthetic sample data.
# Use it to try every change before it goes to the real app. It never touches real data.
#
#   scripts/test-copy.sh          start it  -> http://localhost:8010  (builds the screens, seeds on first run)
#   scripts/test-copy.sh reset    wipe it back to fresh sample data, then start it
#
# Test admin: admin@example.test / password: test   (made-up account, this computer only)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
DATA="$ROOT/data/test-copy"
PORT="${PORT:-8010}"

if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use: the test copy (or something else) is already running." >&2
  echo "Stop it first (Ctrl+C in its terminal, or stop it in the Claude browser pane), then run this again." >&2
  exit 1
fi

if [ "${1:-}" = "reset" ]; then
  rm -rf "$DATA"
  echo "Test copy wiped. Starting fresh."
elif [ -n "${1:-}" ]; then
  echo "Usage: scripts/test-copy.sh [reset]" >&2
  exit 2
fi

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements-dev.txt
(cd frontend && npm install --silent && npm run build >/dev/null)
mkdir -p "$DATA"

export APP_ENV=development TEST_COPY=true DATA_DIR="$DATA" DATABASE_URL="" \
       PUBLIC_URL="http://localhost:$PORT" ALLOW_REGISTRATION=false PYTHONWARNINGS=ignore
cd backend
../.venv/bin/python -m app.cli seed-test-copy
echo "Open http://localhost:$PORT  (Ctrl+C to stop)"
exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --reload --reload-dir app
