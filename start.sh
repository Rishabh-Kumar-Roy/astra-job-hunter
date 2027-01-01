#!/usr/bin/env bash
# One-command local run: ./start.sh
set -e
python3 -m venv .venv 2>/dev/null || true
. .venv/bin/activate
pip install -q -r requirements.txt
echo "Astra starting at http://localhost:8000 (Ctrl+C to stop)"
uvicorn api:app --host 127.0.0.1 --port 8000
