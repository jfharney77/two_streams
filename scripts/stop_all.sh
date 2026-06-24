#!/usr/bin/env bash
set -euo pipefail

echo "Stopping backend (port 8001)..."
BACKEND_PIDS=$(lsof -ti :8001 2>/dev/null || true)
if [ -n "$BACKEND_PIDS" ]; then
  echo "$BACKEND_PIDS" | xargs kill 2>/dev/null || true
  echo "Backend stopped."
else
  echo "No backend process found on port 8001."
fi

echo "Stopping frontend (vite dev server)..."
FRONTEND_PIDS=$(pgrep -f "vite.*--host" 2>/dev/null || true)
if [ -n "$FRONTEND_PIDS" ]; then
  echo "$FRONTEND_PIDS" | xargs kill 2>/dev/null || true
  echo "Frontend stopped."
else
  echo "No frontend process found."
fi

echo "Done."
