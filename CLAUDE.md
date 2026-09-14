# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A side-by-side demo that contrasts **batch** vs **streaming** LLM responses from an Ollama backend. The UI renders N panels (2/4/6/8): the left half fire `/chat/batch` (full response at once), the right half fire `/chat/stream` (SSE token stream). A run is either **concurrent** (all panels at once, so they contend for the GPU) or **sequential** (one at a time), so contention can be separated from the streaming effect. Every finished run is saved as JSON.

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

Tests (from `backend/`): `pip install -r requirements-dev.txt && pytest` — fake Ollama via `httpx.MockTransport` (`tests/conftest.py`), plus real-socket disconnect tests (`tests/test_disconnect.py`). GitLab CI runs them in `test-backend`. No frontend tests or linter.

Reference run: `backend/venv/bin/python scripts/reference_run.py --panels 4` (backend must be running).

Note: `npm run build` overwrites the committed `frontend/dist/`; to just check the build, use `npx vite build --outDir /tmp/somewhere`.

## Architecture

**Backend** (`backend/main.py`) — single-file FastAPI app, no routers/modules. Proxies to Ollama `/api/chat`:
- `_ollama_chat(payload, t_received)` — async generator shared by both chat endpoints. Times everything on the backend relative to request receipt, yields `{token, done, time_to_first_token_ms, time_to_last_token_ms}` per chunk, adds `summary` (server TTFT/TTLT, `inflight_at_start`, Ollama load/prompt/eval ms, `cold_load`) on the done chunk, and raises `OllamaError` for every failure (unreachable, HTTP error incl. unknown model, malformed/non-object JSON, `{"error"}` chunk, truncated stream, timeout).
- `POST /chat/batch` — collects the generator; client-visible time is `time_to_last_token_ms` (`client_ttft_ms` equals it); `internal_ttft_ms` is server-side only. Wrapped in `_until_disconnect`, which cancels the upstream request if the client leaves (returns 499).
- `POST /chat/stream` — re-emits as SSE; failures become one `{error, done: true}` frame. No pre-flight probe (it skewed stream vs batch). On disconnect Starlette cancels the generator; `aclosing` closes the upstream stream immediately.
- `GET /stats` — `ollama_resident` (`/api/ps` size_vram of loaded models — not inference activity) and `gpu` (from `GpuSampler`, one looping `nvidia-smi -lms 500` process started on first use, stopped after 30 s idle / on shutdown). Each has `source` and backend `sampled_at_ms`.
- `POST /runs` / `GET /runs` — save/list run artifacts in `RUNS_DIR` (default `<project>/runs`, gitignored).
- `GET /models`, `GET /health`. Config via `backend/.env`: `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_TIMEOUT_S`, `RUNS_DIR`, `CORS_ORIGINS`.
- Tests inject a fake Ollama by setting `main._transport`; `_ollama_client()` is the only place httpx clients are built.

**Frontend** (`frontend/src/App.jsx`) — single-component React (Vite + Tailwind), no router/state library. Key flow in `handleSubmit`:
- `runPanel(i)` calls `fetch` before its first await and resolves with a result `{index, kind, status, ttft, ttlt, internalTtft, summary, error}`; concurrent mode is `Promise.all(indices.map(runPanel))`, sequential awaits each in turn.
- Stream panels accumulate tokens in `streamAccRef` and flush to React once per animation frame.
- A shared `AbortController` (`abortRef`, `abortRun`) is aborted by Stop, a new submit, panel-count change, `pagehide`, and unmount. Panels carry `status` (running/completed/cancelled/error) shown as a badge.
- After a run: `summarizeRun` feeds the last-run table (one row per mode) and the run is POSTed to `/runs`.
- `/stats` is polled every 500 ms while loading, 3 s when idle; samples live in `samplesRef` (also exported with the run). A model newly present in `/api/ps` is recorded as a load event and drawn on the `Sparkline` charts.
- Panels = `i < panelCount/2` → batch (left), else streaming (right).

**Backend/frontend wiring:** Vite proxies `/chat`, `/health`, `/stats`, `/models`, `/runs` → `http://localhost:8001` (`frontend/vite.config.js`). The proxy hardcodes 8001 while `backend/.env` may point Ollama at a Windows-host IP (WSL setup) — the 8001 port is the FastAPI app, not Ollama.

`logs/backend.log` captures backend output when launched via `start_all.sh`.

**Layout:** `deck/` (pptx, `build_deck.py`, spec, `reference_runs/`), `docs/` (deployment notes, `archive/` of past review specs), `ROADMAP.md` (open work), `CHANGELOG.md` (done work), `DEFERRED_ACTIONS.md` (destructive cleanups awaiting a human).
