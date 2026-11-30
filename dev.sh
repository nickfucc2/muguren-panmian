#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d backend/.venv ]]; then
  python3 -m venv backend/.venv
fi
backend/.venv/bin/pip install -q -r backend/requirements.txt

if [[ ! -d frontend/node_modules ]]; then
  npm --prefix frontend install
fi

cleanup() {
  if [[ -n "${BACK_PID:-}" ]]; then
    kill "$BACK_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

backend/.venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8741 &
BACK_PID=$!

for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do
  if curl -sf http://127.0.0.1:8741/api/health >/dev/null; then
    break
  fi
  sleep 0.3
done

echo "接口 http://127.0.0.1:8741  页面 http://127.0.0.1:4179"
npm --prefix frontend run dev -- --host 127.0.0.1 --port 4179
