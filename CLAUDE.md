# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A side-by-side demo that contrasts **batch** vs **streaming** LLM responses from an Ollama backend. The UI renders N panels (2/4/6/8): the left half fire `/chat/batch` (full response at once), the right half fire `/chat/stream` (SSE token stream). All panels receive the same prompt simultaneously so you can visually compare time-to-first-token (TTFT) / time-to-last-token (TTLT) and watch VRAM usage during inference.

## Commands

Run everything (backend on :8001 + frontend on :5173):
```bash
./scripts/start_all.sh        # backend in background, frontend in foreground
./scripts/stop_all.sh         # kills both by port/process match
```

Run pieces individually:
```bash
./scripts/start_backend.sh    # creates venv, pip install, uvicorn --reload :8001
./scripts/start_frontend.sh   # npm install if needed, vite dev :5173
```

Manual backend (from `backend/`, venv active): `uvicorn main:app --reload --port 8001`
Manual frontend (from `frontend/`): `npm run dev` | `npm run build` | `npm run preview`

There is no test suite, linter, or CI configured.

## Architecture

**Backend** (`backend/main.py`) — single-file FastAPI app, no routers/modules. Proxies to Ollama:
- `GET /health` — config echo
- `GET /stats` — polls Ollama `/api/ps`, sums `size_vram` across loaded models → VRAM in MB
- `POST /chat/batch` — Ollama `/api/generate` with `stream: false`; returns response + timing (TTFT == TTLT since it's one shot)
- `POST /chat/stream` — Ollama `/api/generate` with `stream: true`; re-emits each token as an SSE `data: {json}\n\n` line carrying `token`, `done`, and rolling TTFT/TTLT
- Target Ollama is set via `backend/.env`: `OLLAMA_BASE_URL`, `OLLAMA_MODEL` (defaults `http://localhost:11434`, `qwen2.5:latest`). CORS is wide open (`*`).

**Frontend** (`frontend/src/App.jsx`) — single-component React (Vite + Tailwind), no router/state library. Key flow in `handleSubmit`:
- All fetches are fired *before any await* so the panels start concurrently, then responses are handled per-panel.
- A shared `AbortController` (`abortRef`) cancels in-flight requests when a new prompt is submitted; `AbortError` is swallowed.
- Batch panels `.json()` the whole response; stream panels read `resp.body.getReader()`, buffer partial lines, and parse `data: ` SSE frames, appending tokens to the last assistant message.
- While any panel is loading, a `setInterval` polls `/stats` every 300ms to track current/peak VRAM (peak resets at the start of each request).
- Panels = `i < panelCount/2` → batch (left), else streaming (right).

**Backend/frontend wiring:** Vite proxies `/chat`, `/health`, `/stats` → `http://localhost:8001` (`frontend/vite.config.js`). Note the proxy hardcodes 8001 while `backend/.env` may point Ollama at a Windows-host IP (WSL setup) — the 8001 port is the FastAPI app, not Ollama.

`logs/backend.log` captures backend output when launched via `start_all.sh`.
