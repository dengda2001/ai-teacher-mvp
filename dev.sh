#!/usr/bin/env bash
# 一键起「后端 API + 前端 Vite dev」。生产请分别部署。
set -euo pipefail
cd "$(dirname "$0")"

BE_PORT="${BE_PORT:-8100}"
FE_PORT="${FE_PORT:-5173}"

PYTHON="${PYTHON:-.venv/bin/python}"
if [[ ! -x "$PYTHON" ]]; then
  PYTHON="python3"
fi

cleanup() {
  if [[ -n "${BE_PID:-}" ]]; then
    kill "$BE_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "▶ backend  : http://127.0.0.1:${BE_PORT}"
"$PYTHON" -m api.server --port "$BE_PORT" &
BE_PID=$!

echo "▶ frontend : http://127.0.0.1:${FE_PORT}"
# 前端 proxy 目标写死在 vite.config.ts（8100）。若改 BE_PORT，请同步改 proxy target。
( cd frontend && npm run dev -- --host 127.0.0.1 --port "$FE_PORT" )
