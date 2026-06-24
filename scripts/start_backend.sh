#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"

cd "$BACKEND_DIR"

# Create venv if needed
if [ ! -d ".venv" ] && [ ! -d "venv" ]; then
  echo "Creating Python virtual environment..."
  python3 -m venv venv
fi

# Activate venv
if [ -d "venv/bin" ]; then
  source venv/bin/activate
elif [ -d ".venv/bin" ]; then
  source .venv/bin/activate
elif [ -d "venv/Scripts" ]; then
  source venv/Scripts/activate
elif [ -d ".venv/Scripts" ]; then
  source .venv/Scripts/activate
fi

# Install deps
if [ -f "requirements.txt" ]; then
  pip install -q -r requirements.txt
fi

# Copy .env.example if .env missing
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "⚠ Created .env from .env.example — review it before running."
fi

echo "Starting backend on port 8001..."
uvicorn main:app --reload --host 0.0.0.0 --port 8001
