# PowerPoint Spec — two_streams

A spec for a slide deck that explains the two_streams project.

## Goal & audience
~8 slides / ~6 min for engineers comparing LLM serving modes. Show the batch-vs-streaming demo and
the metrics it surfaces.

## Build notes
16:9; **python-pptx** or hand-author. `slides2video` can narrate it. Source: `CLAUDE.md`, `docs/archive/specs/`.

## Slide outline
1. **Title** — "two_streams — batch vs. streaming LLM responses, side by side."
2. **The question** — How does a full-response (batch) call feel and perform versus a token-streamed
   (SSE) one on the same model?
3. **What it is** — A UI of N panels (2/4/6/8): the left half call `/chat/batch`, the right half call
   `/chat/stream`; all panels get the same prompt simultaneously.
4. **Metrics** — visually compare **time-to-first-token (TTFT)** and **time-to-last-token (TTLT)**,
   and watch **VRAM** usage during inference.
5. **Architecture** — single-file FastAPI backend (`backend/main.py`, port 8001) proxying to
   **Ollama**; React/Vite frontend (port 5173).
6. **Edge cases** — streaming/batch error handling, aborted-stream indicator, VRAM-peak accuracy
   (see `docs/archive/specs/`).
7. **Demo** — fire a prompt across 4 panels; watch streaming win on TTFT.
8. **Closing** — `./scripts/start_all.sh` to run; note no tests/CI; link `CLAUDE.md`.

## Assets to capture
A screenshot of the multi-panel comparison mid-stream, a TTFT/TTLT readout, and the VRAM gauge.
