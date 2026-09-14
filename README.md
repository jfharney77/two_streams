# Two Streams

A side-by-side demo that contrasts batch and streaming LLM responses from an
Ollama backend. The UI renders N panels (2/4/6/8): the left half call
`/chat/batch` (full response at once), the right half call `/chat/stream`
(SSE token stream). Every panel gets the same prompt, either all at once
(concurrent) or one after another (sequential), so you can separate the
effect of streaming from GPU contention.

## Reference run

Recorded 2026-09-13 with `scripts/reference_run.py --panels 4`. It sends one warm-up request,
then does a sequential run and a concurrent run with the prompt "In three sentences, explain why
the sky is blue."

- **Hardware:** laptop with Intel Core Ultra 9 185H and NVIDIA GeForce RTX 4060 Laptop GPU (8 GB).
- **Model:** `qwen2.5:latest` (7.6B, Q4_K_M) on Ollama 0.34.0 on the Windows host, reached from
  the backend in WSL2.
- **Caveat:** the GPU was not idle. `nvidia-smi` showed 42–71% utilization before and during both
  runs, and GPU memory stayed flat at 6,051 MB. Something outside this app was also using the GPU,
  so read these numbers as one data point, not a benchmark.

All timings are measured by the backend and are means over the 2 batch and 2 stream panels.

| Mode | N | Stream TTFT | Stream TTLT | Batch full response | Batch server first token | Max in flight | Cold loads |
|---|---|---|---|---|---|---|---|
| sequential | 4 | 244 ms | 3,577 ms | 3,844 ms | 341 ms | 1 | 0 |
| concurrent | 4 | 513 ms | 8,568 ms | 10,012 ms | 585 ms | 4 | 0 |

Running all four panels at once doubled stream TTFT and raised every completion time by about
2.5×. Streaming's advantage holds in both modes: in the sequential run, the first token reached a
stream panel about 3.6 s before a batch panel received anything. The saved artifacts are in
`deck/reference_runs/`.

## How the numbers are measured

- **TTFT / TTLT:** the backend measures from the moment it receives the request to the first and
  last token it gets from Ollama. Browser rendering is excluded.
- **Batch full response:** a batch reply reaches the browser in one piece, so its client-visible
  TTFT is the same as its TTLT. The server-side first token is shown for reference only.
- **In flight at start:** how many generations this backend had open against Ollama when a request
  arrived, including that request.
- **Cold load:** Ollama's `load_duration` of 500 ms or more, meaning the model had to be loaded
  first.
- **Ollama resident model memory:** the sum of `size_vram` in Ollama's `/api/ps` for loaded
  models. It tracks which models are loaded, not inference activity.
- **GPU memory used / utilization:** from `nvidia-smi` on the backend host. It covers the whole GPU
  and every process.

## Architecture

- `backend/main.py`: a single-file FastAPI app that proxies to Ollama `/api/chat`.
  - `POST /chat/batch`: the full response as JSON, with timings and `summary`
  - `POST /chat/stream`: SSE frames `{token, done, time_to_first_token_ms,
    time_to_last_token_ms}`. The last frame adds `summary`. Any failure ends
    the stream with a single `{error, done: true}` frame.
  - `GET /stats`: `ollama_resident` and `gpu` readings, each with its source
  - `POST /runs`, `GET /runs`: saved run artifacts (`runs/*.json`, or `RUNS_DIR`)
  - `GET /models`, `GET /health`
  - If the client disconnects, the backend closes its request to Ollama, and
    Ollama stops generating.
- `frontend/`: a single-component React app (Vite + Tailwind) in `src/App.jsx`.
- `scripts/`: start/stop scripts, plus `reference_run.py`.
- `deck/`: slide deck, its builder and spec, and the reference run artifacts.
- `docs/`: deployment notes and the archive of earlier review specs.

## Running

Requires an Ollama server with a model pulled (default `qwen2.5:latest`).

```bash
./scripts/start_all.sh      # backend :8001 (background) + frontend :5173 (foreground)
./scripts/stop_all.sh       # kills both

./scripts/start_backend.sh  # backend only: creates venv, pip install, uvicorn --reload
./scripts/start_frontend.sh # frontend only: npm install if needed, vite dev
```

Open http://localhost:5173. Backend logs go to `logs/backend.log` when you start with
`start_all.sh`. Each finished run is saved to `runs/`.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

The tests use a fake Ollama and never need a real one. GitLab CI runs them in the `test-backend`
job.

## Configuration

`backend/.env`:

```
OLLAMA_BASE_URL=http://localhost:11434   # WSL: use the Windows host IP instead
OLLAMA_MODEL=qwen2.5:latest
OLLAMA_TIMEOUT_S=120                     # optional
RUNS_DIR=/path/to/runs                   # optional, default <project>/runs
```

Port 8001 is the FastAPI app, not Ollama. Only the backend needs Ollama's address.

## Project docs

`ROADMAP.md` lists open work. `CHANGELOG.md` records finished work. `docs/archive/` keeps the
earlier review specs.
