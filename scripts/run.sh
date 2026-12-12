#!/usr/bin/env bash
# Start the dashboard with the settings in .env.   PORT=8090 HOST=127.0.0.1 ./scripts/run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; set +a
exec .venv/bin/uvicorn app.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-8090}" --workers 1 --no-server-header
