#!/usr/bin/env bash
# Start the SN116 Ribbed Bracket dashboard: API on 127.0.0.1:8116, UI on http://127.0.0.1:5116
set -e
cd "$(dirname "$0")"
backend/.venv/bin/uvicorn app:app --app-dir backend --host 127.0.0.1 --port 8116 &
API=$!
trap 'kill $API 2>/dev/null' EXIT
cd frontend && npx vite
