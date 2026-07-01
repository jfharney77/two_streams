# Improvements

## Fix batch TTFT (2026-06-24)

**Problem:** `/chat/batch` called Ollama with `stream: false`, which means Ollama buffers the entire generation server-side before responding. The backend received one HTTP response at the end, so both `time_to_first_token_ms` and `time_to_last_token_ms` were set to the same wall-clock value (TTFT == TTLT, which is meaningless).

**Fix:** Changed `/chat/batch` to call Ollama with `stream: true` internally. The backend now:
1. Opens a streaming connection to Ollama.
2. Records `first_token_time` the moment the first non-empty token chunk arrives.
3. Buffers all tokens into a list.
4. After the stream closes, joins the tokens and returns a single JSON response — preserving the existing batch API contract for the frontend.

Result: `time_to_first_token_ms` now reflects true time-to-first-token (model warm-up + prompt-processing latency), while `time_to_last_token_ms` reflects total generation time. The two values will differ meaningfully, which is the whole point of the comparison.

**Files changed:** `backend/main.py` — `chat_batch` endpoint only.

## Real multi-turn context (2026-06-24)

**Problem:** Every request sent only the current message to Ollama; the model had no memory of prior turns within a panel, so follow-up questions ("what was the first thing I said?", "expand on that") were answered without context.

**Fix:**
- **Backend** (`backend/main.py`): Added `HistoryMessage` Pydantic model (`role`, `content`) and a `history: list[HistoryMessage] = []` field to `ChatRequest`. Both `/chat/batch` and `/chat/stream` now switch from Ollama's `/api/generate` (single-prompt) to `/api/chat` (messages array). The messages array is built as `[...history, {role: "user", content: req.message}]`, giving the model full prior-turn context. Token extraction changes from `chunk["response"]` to `chunk["message"]["content"]` to match the `/api/chat` response shape.
- **Frontend** (`frontend/src/App.jsx`): Before mutating panel state on each submit, the current message list for each panel is snapshotted and converted from internal `{role, text}` to `{role, content}` format. This per-panel history is included in the `fetch` body as `history`. Each panel independently accumulates its own conversation, so batch and stream panels each carry their own full context.

**Behavior:** Each panel now supports genuine multi-turn dialogue. You can ask a follow-up in the input box and each panel will answer with awareness of everything said in that panel so far. Panels with the same index position across batch/stream see identical history (since they started from the same initial state), but diverge if their responses differ across turns — which is expected.

**Files changed:** `backend/main.py` (both endpoints + new model), `frontend/src/App.jsx` (`handleSubmit` + deps).

## Streaming error visibility (2026-06-24)

**Problem:** `/chat/stream` returned `StreamingResponse(generate(), ...)` immediately, before any Ollama I/O happened. If Ollama was unreachable or returned an error, the client had already received HTTP 200 and the error was silently swallowed — the streaming panel just hung or closed with no content. Separately, mid-stream failures (connection drop, timeout after tokens started) had no way to surface back to the client.

**Fix:**
- **Pre-stream validation** (`backend/main.py`): Before constructing `StreamingResponse`, a quick probe hits Ollama's `/api/tags` endpoint (5 s timeout). `ConnectError` → `502`, `TimeoutException` → `504`, bad HTTP status → `502`. These are raised as `HTTPException` so FastAPI returns a real error response the client can act on.
- **Mid-stream SSE error events** (`backend/main.py`): The `generate()` body is wrapped in `try/except`. On any exception after streaming has started (the HTTP 200 is already sent), the generator yields `data: {"error": "...", "done": true}\n\n` so the client knows the stream ended abnormally.
- **Frontend error handling** (`frontend/src/App.jsx`): The streaming panel now checks `resp.ok` immediately after `await fetchPromise`; a non-2xx response reads the JSON `detail` field and shows it as an error message (loading state cleared). Inside the SSE parse loop, `payload.error` is checked first; on match, the placeholder assistant message is replaced with the error text and the read loop exits via a labelled `break outer`.

**Files changed:** `backend/main.py` (`chat_stream` endpoint), `frontend/src/App.jsx` (streaming panel handler in `handleSubmit`).

## VRAM peak as session high-water mark (2026-06-24)

**Problem:** The `useEffect` that starts VRAM polling ran `setVramStats(prev => ({ ...prev, peak: 0 }))` every time `anyLoading` flipped to `true`. This meant submitting a new prompt silently zeroed out the peak before any poll results came in — losing the high-water mark from the previous request and creating a race window where the reset could land after the first poll, wiping an already-meaningful reading.

**Fix:**
- Removed the automatic `peak: 0` reset from the `anyLoading` effect entirely. Peak now accumulates across all requests in the session (true high-water mark).
- Extracted the reset into a `resetPeak` callback (`useCallback`).
- Added a **Reset Peak** button in the header (next to the Peak display) that calls `resetPeak`, giving the user explicit control over when the high-water mark clears.

**Files changed:** `frontend/src/App.jsx` only.

## Batch endpoint error handling (2026-06-24)

**Problem:** `/chat/batch` had no exception handling around its httpx calls. A connection failure, timeout, or bad HTTP status from Ollama propagated as an unhandled exception, producing a raw 500 traceback in the response body with no actionable detail for the client.

**Fix:** The httpx block in `chat_batch` is now wrapped in `try/except` for the three failure modes:
- `httpx.ConnectError` → `502` with `"Cannot reach Ollama at <url>: <reason>"`
- `httpx.TimeoutException` → `504` with `"Ollama at <url> timed out after 120 s"`
- `httpx.HTTPStatusError` → `502` with Ollama's status code and first 200 chars of response body

These raise `HTTPException` so FastAPI serialises them as `{"detail": "..."}` JSON with the correct HTTP status — matching the error contract already established by the stream endpoint's pre-stream probe.

**Files changed:** `backend/main.py` (`chat_batch` endpoint only).

## Interrupted-stream marking (2026-06-24)

**Problem:** When a new prompt was submitted while panels were still generating, the in-flight requests were aborted via `AbortController`. Streaming panels showed a partial assistant message with no indication it was cut off; that partial text was then included verbatim in the next request's history, polluting the model's context with a mid-sentence fragment.

**Fix (frontend only, `frontend/src/App.jsx`):**

- **Truncated flag**: The `setPanels` reset at the start of each submit now checks each panel. If the panel was `loading` and its last message is an assistant message, that message is stamped `truncated: true` before the new user message is appended. This happens atomically in the same state update, so there is no race window.
- **`[interrupted]` label**: `ChatMessage` now accepts a `truncated` prop. When set, the bubble renders at 40% opacity and appends a dim `[interrupted]` badge after the text so the user can see at a glance which responses were cut short.
- **History filtering**: `panelHistories` (snapshotted before each submit) now walks the message list and skips any message with `truncated: true`, plus any `user` message whose following message is truncated or absent (covers both stream aborts, which leave a partial assistant message, and batch aborts, which leave a dangling user turn with no response).
- **Batch loading leak fix**: The batch `.catch` handler previously swallowed `AbortError` entirely, leaving `loading: true` on the panel forever (masked only because a new submit resets it). It now calls `updatePanel(i, () => ({ loading: false }))` on abort to clear the flag correctly.

**Files changed:** `frontend/src/App.jsx` only.

## Runtime model selection (2026-06-24)

**Problem:** The model used for inference was fixed at startup via `OLLAMA_MODEL` in `.env`. Switching models required editing the env file and restarting the backend — not practical for quick experiments comparing model speed or quality.

**Fix:**
- **Backend** (`backend/main.py`): New `GET /models` endpoint proxies Ollama's `GET /api/tags`, returning `{"models": [...names], "default": OLLAMA_MODEL}`. Both `chat_batch` and `chat_stream` now accept an optional `model` field on `ChatRequest` (Pydantic `str | None = None`) and pass `req.model or OLLAMA_MODEL` to Ollama — so the env default still applies when no model is sent.
- **Frontend** (`frontend/src/App.jsx`): On mount, fetches `/models` and populates `availableModels` / `selectedModel` state. A `<select>` element is rendered in the header (right of the Peak/Reset controls) listing all installed Ollama models; the env-configured default is pre-selected. Each request body now includes `model: selectedModel`. The selector is disabled while any panel is loading to prevent a mid-stream model switch.
- **Vite proxy** (`frontend/vite.config.js`): `/models` added to the proxy table so the dev server forwards it to the backend.

**Behavior:** Users can switch models from the header without restarting. If only one model is installed the selector still renders but does nothing interesting. If Ollama is unreachable on mount the selector is simply hidden (empty `availableModels`).

**Files changed:** `backend/main.py`, `frontend/src/App.jsx`, `frontend/vite.config.js`.

## Panel count change confirmation (2026-06-24)

**Problem:** Changing the panel count selector immediately wiped all conversation history with no warning. Mid-conversation, this was easy to trigger accidentally.

**Fix (frontend only, `frontend/src/App.jsx`):**

- `hasMessages` derived value tracks whether any panel has at least one message.
- `handleCountChange` now branches: if panels are empty, the count changes immediately (same as before). If any panel has messages, the new count is stored in a `pendingCount` state instead.
- While `pendingCount` is set, an inline amber confirmation banner renders between the input form and the panel grid. The banner names the target count and offers **Confirm** / **Cancel** buttons.
- The select visually reflects `pendingCount` (shows the requested value) while the banner is shown; cancelling restores it to the current `panelCount`.
- Confirming calls `applyCountChange`, which sets `panelCount`, resets all panels, and clears `pendingCount`.

**Files changed:** `frontend/src/App.jsx` only.

## Per-panel prompt prefix (2026-06-24)

**Feature:** Each panel has an independent prompt prefix — a snippet of text (persona, instruction, few-shot example, etc.) that is silently prepended to the shared message before being sent to the backend. This allows side-by-side comparison of how the same base prompt behaves under different system-style instructions, without cluttering the chat history.

**Implementation (`frontend/src/App.jsx` only):**

- `prefix: ''` and `prefixOpen: false` added to `initPanels`. `prefix` persists across submissions (the `setPanels` reset in `handleSubmit` now carries `p.prefix` / `p.prefixOpen` forward). Prefix resets only when the panel count changes.
- `handlePrefixChange(idx, val)` and `handleTogglePrefix(idx)` callbacks use `updatePanel` to update individual panels.
- Each `ChatPanel` receives `prefix`, `prefixOpen`, `onPrefixChange`, `onTogglePrefix`. A small `▸ prefix` / `▾ prefix` toggle button sits in the panel header alongside the title; it turns indigo and shows a `•` indicator when the editor is collapsed but the prefix is non-empty. When open, a 2-row textarea appears below the header bar (collapsible).
- In `handleSubmit`, per-panel prefixes are snapshotted as `panelPrefixes` before any `await`. For each fetch, `effectiveMsg = prefix ? \`${prefix}\n\n${msg}\` : msg`. The user message appended to the visible chat history remains the raw shared `msg`, so prefixes are invisible in the conversation bubbles.

**Files changed:** `frontend/src/App.jsx` only.

## PowerPoint slide deck (2026-06-25)

Added `build_deck.py` (python-pptx) — generates `two_streams.pptx`, an 8-slide 16:9 deck per
`POWERPOINT_SPEC.md`. Run `python3 build_deck.py` from the project root to (re-)generate the file.
Slides: Title → The Question → What It Is → Metrics → Architecture → Edge Cases → Demo → Closing.
Color scheme mirrors the app's dark-navy/sky-blue palette; all content sourced from `CLAUDE.md`
and `IMPROVEMENTS.md`.

## Configurable CORS origins (2026-06-24)

**Problem:** `allow_origins=["*"]` was hardcoded in `backend/main.py` with no way to restrict it for deployments. Additionally, pairing `allow_credentials=True` with `allow_origins=["*"]` violates the CORS spec — browsers reject credentialed wildcard responses (latent bug, harmless only because the frontend sends no credentials).

**Fix (`backend/main.py`, `backend/.env.example`):**

- `CORS_ORIGINS` env var added (default `*`). Parsed at startup: a single `*` stays as-is; otherwise the value is split on commas into a list of specific origins.
- `allow_credentials` is derived automatically: `False` when using wildcard (spec-correct), `True` when specific origins are provided.
- `.env.example` documents the new variable with an inline comment explaining the wildcard/credentials constraint.
- Local-dev behavior is unchanged — `CORS_ORIGINS` unset defaults to `*`.

**Files changed:** `backend/main.py`, `backend/.env.example`.

## Honest batch TTFT display (2026-07-01)

**Problem (CRITIQUE_SPEC.md):** The batch panel showed the server-internal first-token time as its TTFT. But the client receives nothing until the whole response arrives, so the user's true batch TTFT equals its TTLT. Rendering a low TTFT made batch look nearly as responsive as streaming, contradicting the demo's purpose.

**Fix:**
- `backend/main.py` `chat_batch` now returns `client_ttft_ms` (== TTLT, the real client-visible latency) and `internal_ttft_ms` (Ollama's internal first-token time, informational) alongside `time_to_last_token_ms`. The misleading `time_to_first_token_ms` field is gone.
- `frontend/src/App.jsx`: batch handler maps `client_ttft_ms` → `timing.ttft` and `internal_ttft_ms` → `timing.internalTtft`.
- `TimingBar` now takes `isBatch`/`internalTtft`; batch panels label the primary row **TTFT (client)** and add a muted secondary **TTFT (server)** row so the batching cost gap is visible. Stream panels are unchanged (single **TTFT** row).

**Files changed:** `backend/main.py`, `frontend/src/App.jsx`.

## rAF-batched streaming renders (CRITIQUE_SPEC_2, 2026-07-01)

**Problem:** The streaming handler called `updatePanel` (→ `setPanels` with a full-array functional updater) on *every* SSE token. With 8 panels streaming at 20–50 tok/s that is 160–400 `setPanels` enqueues/sec, each re-rendering the whole panels subtree — visible jank, a flickering VRAM badge, and a laggy input field exactly when the demo should look best.

**Fix (`frontend/src/App.jsx`):** Decoupled token *accumulation* from React state *flush*.
- Added `streamAccRef` (per-panel `{ text, ttft, ttlt, dirty }` accumulators), plus `rafPendingRef` / `rafIdRef` guards.
- In the `reader.read()` loop, each token now mutates the panel's accumulator synchronously and calls `scheduleFlush()` instead of `updatePanel`.
- `scheduleFlush()` registers a single `requestAnimationFrame(flushAllDirty)` and is idempotent while one is pending.
- `flushAllDirty()` collects all dirty accumulators and commits them in **one** `setPanels` call — so all concurrently streaming panels share one render per frame (~60/s) rather than one per token.
- Stream end flushes synchronously (`flushAllDirty()`) to commit trailing tokens with no frame delay; the `finally` block deletes the accumulator. On new submit / abort, the pending rAF is cancelled and accumulators are cleared. The in-stream error path deletes its accumulator before writing the error so no pending flush overwrites it.

**Unchanged:** batch panels, abort handling, history snapshotting, VRAM polling, and prefix logic all behave exactly as before. On slow models the rAF simply carries at most one token per frame — no visible difference.

**Files changed:** `frontend/src/App.jsx` (`handleSubmit` streaming branch + new refs/callbacks).

## Cancel orphaned Ollama generations on abort (CRITIQUE_SPEC_3, 2026-07-01)

**Problem:** When a new prompt was submitted before the previous one finished (the primary usage pattern), the frontend's `abortRef.current.abort()` only tore down the browser→FastAPI connection. Server-side, both endpoints kept consuming the full Ollama response: the streaming `generate()` generator had no `request` parameter and no disconnect check, and the batch loop ran start-to-finish. Ollama serialises generation per GPU, so orphaned sessions queued ahead of the new prompt and inflated its TTFT/TTLT — corrupting the exact metrics the demo exists to show. At 4–8 panels this compounded (up to 8 orphans blocking 8 new requests).

**Fix (`backend/main.py`, server-side only per the spec):**
- Imported `Request` from `fastapi`.
- `chat_stream(req)` → `chat_stream(req, request)`; the nested `generate()` closure now closes over `request`. After each SSE `yield`, it checks `await request.is_disconnected()` and, on disconnect, emits a terminal `{"done": true, "cancelled": true}` frame and breaks. Breaking exits the `async with client.stream(...)` block, which closes the httpx connection to Ollama and terminates that generation.
- `chat_batch(req)` → `chat_batch(req, request)`; the internal-streaming loop now checks `await request.is_disconnected()` after appending each token and breaks, closing the Ollama stream early.

**Net effect:** Aborting a prompt frees the GPU within roughly one token-iteration, so the next prompt gets clean, uncontested measurements. Frontend abort logic is unchanged (`AbortError` still swallowed, loading state still cleared).

**Files changed:** `backend/main.py` (`chat_batch` + `chat_stream`).

## Per-panel prefix as persistent system message (CRITIQUE_SPEC_4, 2026-07-01)

**Problem:** The per-panel prefix was merged into the *current* user turn only (`effectiveMsg = \`${prefix}\n\n${msg}\``) while the bare `msg` was stored in panel history. On turn 2+, history replayed the unprefixed text, so Ollama's accumulated context no longer carried the instruction — the feature worked on turn 1 and silently drifted back to default behaviour afterwards, with the persistent prefix textarea implying otherwise.

**Fix (Option B — system role):**
- **Backend** (`backend/main.py`): Added `prefix: str | None = None` to `ChatRequest`. New `_build_messages(req)` helper builds the `/api/chat` messages array and, when a non-empty prefix is present, prepends `{"role": "system", "content": prefix}` as the first element. Both `chat_batch` and `chat_stream` now call it. No system message is injected when the prefix is empty/absent.
- **Frontend** (`frontend/src/App.jsx`): Dropped the `effectiveMsg` construction. The request body now sends `message: msg` (bare) and `prefix: panelPrefixes[i] || undefined` as a separate field. Stored panel history remains the bare shared message, so chat bubbles are unchanged and the prefix stays a per-panel configuration rather than a user utterance.

**Behavior:** A prefix like "Respond only in haiku form" now conditions every turn of that panel's conversation, because a system instruction is re-sent on each request independent of stored history. Changing/clearing the prefix takes effect on the next submit without corrupting prior history. Panels without a prefix are byte-for-byte identical to before.

**Files changed:** `backend/main.py`, `frontend/src/App.jsx`.
