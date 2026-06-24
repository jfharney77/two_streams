#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

mkdir -p "$PROJECT_ROOT/logs"

BACKEND_PID=""

cleanup() {
  echo ""
  echo "Shutting down..."
  if [ -n "$BACKEND_PID" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
    kill "$BACKEND_PID" 2>/dev/null
    wait "$BACKEND_PID" 2>/dev/null || true
    echo "Backend stopped."
  fi
  echo "Done."
}

trap cleanup SIGINT SIGTERM EXIT

# Start backend in background
echo "Starting backend (log: logs/backend.log)..."
"$SCRIPT_DIR/start_backend.sh" > "$PROJECT_ROOT/logs/backend.log" 2>&1 &
BACKEND_PID=$!

sleep 2
if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
  echo "Backend failed to start. Check logs/backend.log"
  exit 1
fi
echo "Backend running (PID $BACKEND_PID)"

# Start frontend in foreground
"$SCRIPT_DIR/start_frontend.sh"
