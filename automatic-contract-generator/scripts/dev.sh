#!/usr/bin/env bash
# Local development without Docker (SQLite, this computer only).
#   scripts/dev.sh          -> builds the UI once and serves everything on http://localhost:8000
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements-dev.txt
(cd frontend && npm install --silent && npm run build)
cd backend
APP_ENV=development exec ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
