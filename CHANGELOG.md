# Changelog

Newest first. Entries before 2026-09-13 are condensed from `docs/archive/IMPROVEMENTS.md`,
which has the full write-ups, and from the review specs in `docs/archive/`.

## 2026-09-13: Improvement spec (IMPROVEMENT_SPEC_2026-09-11.md)

### Measurements
- Both chat endpoints now share one `_ollama_chat` generator that times each request on the
  backend, from when the request arrives to the first and last token from Ollama. The final
  event carries a `summary`: server TTFT/TTLT, `inflight_at_start`, Ollama's
  load/prompt/eval durations, `cold_load`, `received_at_ms`.
- Added a sequential mode that runs panels one at a time, next to the existing concurrent mode.
  A last-run table shows N, the concurrency, the model, and mean timings for each mode.
- Batch panels show one client-visible number ("Full response"). The server-side first token is
  shown as reference only. A methodology section explains how each number is measured.
- Removed the `/api/tags` probe that ran before every stream. It added an extra Ollama round-trip
  to stream panels only.

### Tests and CI
- `backend/tests/`: 30 pytest cases. They cover SSE framing and monotonic timings, the batch timing
  fields, every upstream failure mode (unreachable, unknown model, truncated stream, dropped
  connection, malformed or non-object JSON, error object mid-stream, timeout), `/stats`, `/runs`,
  and real-socket disconnect tests.
- New `test-backend` job in `.gitlab-ci.yml`. `deploy-backend` now needs it.

### Cancellation
- The batch endpoint watches for client disconnect and cancels its Ollama request. The stream
  endpoint closes its upstream generator as soon as Starlette cancels it.
- UI: a Stop button, plus automatic aborts on pagehide, unmount, and panel-count changes. Each
  panel shows a Completed, Cancelled, or Error badge.

### GPU readouts
- `/stats` returns `ollama_resident` (Ollama `/api/ps` memory for loaded models) and `gpu`
  (`nvidia-smi` memory and utilization for the whole GPU). Each reading includes its source and a
  backend timestamp. One looping `nvidia-smi -lms 500` process supplies the GPU samples.
- UI: a telemetry strip with source labels, separate GPU utilization and GPU memory sparklines,
  model-load markers, and a cold-load flag on each panel.

### Results and layout
- `POST /runs` saves each run to `runs/*.json`, and `GET /runs` lists the saved files.
  `scripts/reference_run.py` repeats a UI run from the command line.
- Moved the deck files to `deck/` and the review history to `docs/archive/`. Added `ROADMAP.md`
  and this file.

## 2026-07-01: Review specs 1–4
- **Honest batch TTFT (CRITIQUE_SPEC):** batch shows client TTFT = TTLT, server TTFT secondary.
- **rAF-batched streaming renders (CRITIQUE_SPEC_2):** one `setPanels` per animation frame
  instead of one per token.
- **Cancel orphaned generations (CRITIQUE_SPEC_3):** both endpoints stop reading from Ollama when
  the browser disconnects.
- **Prefix as system message (CRITIQUE_SPEC_4):** per-panel prefix is sent as a `system` role
  on every turn, not merged into the first user message.

## 2026-06-25
- PowerPoint deck (`deck/build_deck.py` → `deck/two_streams.pptx`) per `deck/POWERPOINT_SPEC.md`.

## 2026-06-24: specs/01–10 (see `docs/archive/specs/`, consolidated in `docs/archive/ideas.txt`)
- 01 Batch streams Ollama internally to capture real server TTFT.
- 02 Multi-turn context via `/api/chat` with per-panel history.
- 03 Streaming errors surface (then: pre-stream probe + SSE error frames).
- 04 Batch errors map to 502/504 with a JSON `detail`.
- 05 VRAM peak became a session high-water mark with a Reset button.
- 06 Interrupted streams are marked and excluded from history.
- 07 Changing panel count asks for confirmation when history exists.
- 08 Runtime model selection from `/models`.
- 09 Per-panel prompt prefix.
- 10 `CORS_ORIGINS` env var; credentials disabled with wildcard.
