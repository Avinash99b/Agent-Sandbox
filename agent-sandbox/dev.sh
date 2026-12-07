#!/usr/bin/env bash
# Local dev helper: one command, no Docker.
#   ./dev.sh            build the SPA (if needed) and serve everything on :8000
#   DEV=1 ./dev.sh      hot reload: Vite on :5173 proxying /api to uvicorn on :8000
set -euo pipefail
cd "$(dirname "$0")"

export DATA_DIR="${DATA_DIR:-$PWD/data}"
export AUTH_TOKEN="${AUTH_TOKEN:-dev}"
export BASE_URL="${BASE_URL:-http://localhost:8000}"
export PORT="${PORT:-8000}"
PY=./.venv/bin/python
[ -x "$PY" ] || { python3 -m venv .venv && ./.venv/bin/pip install -q -r backend/requirements.txt; }

if [ ! -d .venv ]; then :; fi
if ! ./.venv/bin/python -c "import fastapi" 2>/dev/null; then
  ./.venv/bin/pip install -q -r backend/requirements.txt
fi

if [ "${DEV:-0}" = "1" ]; then
  (cd frontend && [ -d node_modules ] || npm install --silent)
  # --forwarded-allow-ips="": never let X-Forwarded-For decide the client ip
  # (uvicorn trusts 127.0.0.1 by default, which would defeat the login rate limit)
  ./.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload \
    --forwarded-allow-ips="" &
  (cd frontend && API_ORIGIN=http://127.0.0.1:8000 npm run dev)
else
  if [ ! -f frontend_dist/index.html ]; then
    (cd frontend && npm install --silent && npm run build)
  fi
  echo "→ http://localhost:8000   (token: $AUTH_TOKEN)"
  [ -n "${OPENAI_KEY:-}" ] || echo "  no OPENAI_KEY: DEMO mode (scripted model, real tools)"
  exec ./.venv/bin/python -m backend.run
fi
