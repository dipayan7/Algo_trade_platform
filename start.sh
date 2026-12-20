#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

if [ ! -f "trader/config.json" ] && [ -f "trader/config.example.json" ]; then
  cp trader/config.example.json trader/config.json
fi

PORT="${PORT:-8000}"
echo "Starting BharatTrader (NSE · DhanHQ v2) on http://127.0.0.1:${PORT}"
exec .venv/bin/uvicorn backend.server:app --host 127.0.0.1 --port "${PORT}"
