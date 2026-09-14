# Two Streams

A side-by-side demo that contrasts batch vs streaming LLM responses from an
Ollama backend. The UI renders N panels (2/4/6/8): the left half call
`/chat/batch` (full response at once), the right half call `/chat/stream`
(SSE token stream). All panels receive the same prompt simultaneously so you
can visually compare time-to-first-token (TTFT) and time-to-last-token
(TTLT), and watch VRAM usage while inference runs.

## Architecture

- `backend/main.py` — single-file FastAPI app that proxies to Ollama:
  - `GET /health` — config echo
  - `GET /stats` — polls Ollama `/api/ps` and sums `size_vram` across loaded
    models to report VRAM in MB
  - `POST /chat/batch` — Ollama `/api/generate` with `stream: false`;
    returns the response plus timing
  - `POST /chat/stream` — Ollama `/api/generate` with `stream: true`;
    re-emits each token as an SSE frame carrying `token`, `done`, and
    rolling TTFT/TTLT
- `frontend/` — single-component React app (Vite + Tailwind) in
  `src/App.jsx`. All panel fetches are fired before any await so they start
  concurrently; a shared AbortController cancels in-flight requests on a new
  prompt; while any panel is loading, `/stats` is polled every 300 ms to
  track current and peak VRAM.
- Vite proxies `/chat`, `/health`, `/stats` to the backend on port 8001
  (`frontend/vite.config.js`).

## Running

Requires an Ollama server with a model pulled (default `qwen2.5:latest`).

```bash
./scripts/start_all.sh      # backend :8001 (background) + frontend :5173 (foreground)
./scripts/stop_all.sh       # kills both

./scripts/start_backend.sh  # backend only: creates venv, pip install, uvicorn --reload
./scripts/start_frontend.sh # frontend only: npm install if needed, vite dev
```

Open http://localhost:5173. Backend logs land in `logs/backend.log` when
started via `start_all.sh`.

## Configuration

`backend/.env`:

```
OLLAMA_BASE_URL=http://localhost:11434   # WSL: use the Windows host IP instead
OLLAMA_MODEL=qwen2.5:latest
```

Note the 8001 port is the FastAPI app, not Ollama — Ollama's address only
matters to the backend.

## Status

Working demo. No test suite, linter, or CI configured. The various
`CRITIQUE_SPEC*.md` files and `IMPROVEMENTS.md` record review passes;
`two_streams.pptx` (built by `build_deck.py`) is a presentation about the
project.
