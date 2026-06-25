# Critique & Spec 3

## Criticism

**Aborting a prompt cancels only the browser-to-server connection; Ollama keeps generating, so orphaned GPU work competes with the next request and corrupts the metrics the demo is built to show.**

When a user submits a new prompt before the previous one finishes — the primary usage pattern in a comparison demo — `App.jsx:225` calls `abortRef.current.abort()`. This tears down the browser's fetch connection to FastAPI, but the server-side work continues uninterrupted:

**Streaming endpoint (`/chat/stream`):** The `generate()` async generator (`main.py:159–188`) runs inside a `StreamingResponse`. Starlette/uvicorn detects the client disconnect and stops consuming frames from the generator, but it does *not* cancel the generator itself. The inner `httpx.AsyncClient.stream()` loop (`main.py:165–185`) keeps calling `resp.aiter_lines()` and yielding SSE frames into the void until Ollama finishes the entire response. There is no `request.is_disconnected()` check, no `anyio` cancel scope, and no teardown of the `httpx` connection.

**Batch endpoint (`/chat/batch`):** Even simpler to see: `main.py:109–125` is a single `async with httpx.AsyncClient(timeout=120.0)` block that runs from first byte to last regardless of client state. There is no mechanism by which an HTTP disconnect can reach into this coroutine.

**Net effect with 4+ panels:** A resubmit while 4 streaming panels are mid-response leaves 4 Ollama `generate` sessions fully running in parallel with the 4 new ones. Ollama serialises generation internally (one active KV cache at a time per GPU); the orphans queue ahead of or interleave with the new requests. TTFT for the second prompt is inflated by the time Ollama spends finishing the first prompt's generation — precisely the metric the demo is designed to measure. At 8 panels the situation is doubled: up to 8 orphaned sessions blocking 8 new ones.

**Evidence in code:**

| Location | What it shows |
|---|---|
| `App.jsx:225–226` | `abortRef.current.abort()` — browser-side only |
| `App.jsx:279` | `signal: controller.signal` wires abort to the fetch transport, not to backend logic |
| `main.py:159` | `async def generate():` — no `request` parameter, so disconnect state is inaccessible |
| `main.py:164–185` | `async with httpx.AsyncClient(timeout=120.0) as client:` — runs to completion |
| `main.py:109–125` | Batch endpoint: same `httpx` block, no early-exit path |
| `main.py:138` | `StreamingResponse(generate(), ...)` — Starlette does not propagate disconnect into the generator |

**Why this is distinct from existing critiques:**
- CRITIQUE_SPEC covers TTFT *labelling* (what the numbers mean).
- CRITIQUE_SPEC_2 covers React *render frequency* (client-side).
- This critique covers *server-side resource lifecycle*: work that was cancelled from the user's perspective continues consuming GPU, VRAM bandwidth, and Ollama's scheduler slots, directly inflating the timing numbers in the next run.

---

## Spec

### Goal

Ensure that when the browser aborts a request, the corresponding Ollama generation is also terminated — freeing GPU immediately so the next prompt gets clean, uncontested measurements.

### Approach

**1. Pass `Request` into both endpoint handlers and poll `request.is_disconnected()`.**

FastAPI allows injecting the Starlette `Request` object as a parameter. Inside the streaming generator's inner loop, after each `yield`, check `await request.is_disconnected()` and break if `True`. For the batch endpoint, add the same check after each Ollama chunk is consumed.

**2. Cancel the `httpx` stream on disconnect.**

Breaking the inner loop exits the `async with client.stream(...)` context manager, which calls `resp.aclose()` on the Ollama response. This sends a TCP RST or clean close to Ollama, causing it to terminate that generation. The `httpx` `AsyncClient` is already inside `async with`, so cleanup is automatic on exit.

**3. Emit a terminal SSE frame before exiting the streaming generator (optional but clean).**

If disconnect is detected mid-stream, yield `data: {"done": true, "cancelled": true}\n\n` before returning so any client that reconnected briefly still sees a clean stream termination (defensive; the original client is already gone).

**4. No change to the frontend abort logic.**

`abortRef.current.abort()` already does the right thing from the browser side. The fix is entirely server-side.

### Specific changes

| File | Change |
|---|---|
| `backend/main.py` | Add `from fastapi import Request` import |
| `backend/main.py` | `chat_stream(req: ChatRequest)` → `chat_stream(req: ChatRequest, request: Request)` |
| `backend/main.py` | Pass `request` into `generate()` closure (or make it a nested function that closes over `request`) |
| `backend/main.py` | After each `yield f"data: ..."` inside `generate()`, add: `if await request.is_disconnected(): break` |
| `backend/main.py` | `chat_batch(req: ChatRequest)` → `chat_batch(req: ChatRequest, request: Request)` |
| `backend/main.py` | Inside the batch `async for line in resp.aiter_lines():` loop, add: `if await request.is_disconnected(): break` after appending each token |

### Acceptance criteria

1. Submit a prompt with 4 panels, wait ~1 second, then submit a new prompt. The second prompt's TTFT should be comparable to a cold-start measurement — not inflated by the first generation still running.
2. In the Ollama process logs (or `ollama ps` output polled via `/stats`), no orphaned generation appears after a resubmit: VRAM usage drops to a single active model session within ~500 ms of the abort.
3. The streaming endpoint's `generate()` generator exits within one iteration-delay of the browser disconnect (verified by adding a `print("generator exiting")` in the break path during local testing).
4. Batch endpoint: submitting a new prompt while a slow batch is in-flight causes the old batch's `httpx` stream to close, observable as Ollama finishing early rather than generating the full response.
5. No regression in abort error handling in the frontend: `AbortError` is still swallowed, the loading indicator clears, and the next prompt starts cleanly.
6. The probe GET in `chat_stream` (`main.py:149–157`) is unaffected — it uses a short-lived client with a 5 s timeout and completes before the main stream starts.
