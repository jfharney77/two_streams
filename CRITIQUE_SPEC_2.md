# Critique & Spec 2

## Criticism

**Every streaming token triggers a full `setPanels` state update, flooding React with O(panels × token_rate) renders per second and making the demo visibly janky at high panel counts.**

The streaming response handler in `App.jsx:376–380` calls `updatePanel(i, ...)` — which itself calls `setPanels` with a functional updater — on **every single SSE token** received from every streaming panel. With 8 panels all streaming simultaneously at a typical 20–50 tok/s, that is 160–400 `setPanels` enqueues per second. Each enqueue:

1. Applies a functional updater that allocates a new panels array (`[...prev]`) plus a new panel object (`{ ...next[idx], ... }`).
2. Schedules a React re-render that touches **all** panels, not just the one that received the token.
3. Triggers child re-renders of every `ChatPanel` (including the batch panels that are simply waiting), every `ChatMessage` list, and the `TimingBar` for every panel.

React 18's automatic batching helps collapse *synchronous* calls but does not collapse *async* functional updates arriving one at a time from independent `ReadableStream` readers running in separate microtask chains. Each `await reader.read()` resumes in its own microtask, so updates from different panels are interleaved rather than batched. The result is a sustained render-per-token cadence for each panel.

**Observable symptom:** At 8 panels with a fast model (e.g. `qwen2.5:latest` on a GPU), the UI scrolls sluggishly, the VRAM badge flickers, and the input field can lag — exactly when the demo is supposed to be visually compelling.

**Evidence in code:**

- `App.jsx:376–380` — `updatePanel(i, ...)` called inside the innermost token loop with no buffering or debounce.
- `App.jsx:201–207` — `updatePanel` unconditionally calls `setPanels` with a full array functional updater.
- `App.jsx:349–382` — the `outer: while(true)` loop awaits `reader.read()` each iteration; each continuation is a separate microtask, preventing React from batch-collapsing them automatically.
- `App.jsx:509` — grid uses `gridTemplateRows: repeat(${half}, 1fr)`, so all batch *and* stream panels share one React subtree; a re-render of the parent re-evaluates the whole grid.

There is no debounce, no `useTransition`/`startTransition`, and no per-panel ref accumulator to separate "accumulate tokens" from "flush to state". The architecture treats display state and accumulation state as the same object, so every token is immediately a layout-triggering update.

---

## Spec

### Goal

Decouple **token accumulation** from **React state flush** so that the panels render at a human-perceivable frame rate (~30–60 fps) regardless of how fast Ollama generates tokens, without introducing artificial delay in the displayed text.

### Approach

**1. Accumulate tokens in a ref, flush to state on animation frames.**

For each streaming panel, maintain a per-panel accumulator ref (plain JS object — not React state) that holds the growing `fullText` string and `latestTiming`. Inside the `reader.read()` loop, update the ref synchronously with each token. Register a single `requestAnimationFrame` callback (idempotent — skip if one is already pending) that reads all dirty accumulators and calls `setPanels` exactly once per frame, writing all pending panel updates in one pass.

This reduces `setPanels` calls from O(token_count) to O(frame_count) — from ~400/s to ~60/s — while keeping displayed text lag under one frame (≤16 ms).

**2. One batched `setPanels` per frame covers all concurrently streaming panels.**

Because the RAF callback fires once per frame and reads all accumulators, multiple panels' worth of token updates are committed in a single `setPanels` call. React renders the whole panels array once per frame instead of hundreds of times.

**3. No change to batch panels, abort logic, or history snapshotting.**

Batch panels receive a single update on response completion; they are unaffected. The `AbortController` path still works: on abort, cancel the pending RAF and clear accumulators.

### Specific changes

| File | Change |
|---|---|
| `frontend/src/App.jsx` | Add `streamAccRef = useRef({})` (keyed by panel index) to hold `{ text, ttft, ttlt, dirty }` per in-flight stream. |
| `frontend/src/App.jsx` | In the streaming handler's `reader.read()` loop, write `streamAccRef.current[i].text` and timing fields **without calling `updatePanel`**; set `.dirty = true`. |
| `frontend/src/App.jsx` | After writing to the ref, call `scheduleFlush()`: a function that calls `requestAnimationFrame(flushAllDirty)` only if no RAF is already scheduled (tracked with a boolean ref). |
| `frontend/src/App.jsx` | `flushAllDirty`: iterate `streamAccRef.current`, collect all dirty entries, call **one** `setPanels` functional updater that applies all pending text/timing updates, then reset `dirty` flags and clear the RAF guard. |
| `frontend/src/App.jsx` | On abort / stream end: call a final synchronous flush (not RAF) to commit any trailing tokens, then clean up the accumulator entry. |

### Acceptance criteria

1. With 8 panels streaming simultaneously, DevTools Performance shows `setPanels` fires at ≤ 60 times/sec per streaming session, not once per token.
2. No token is visually skipped or delayed more than one animation frame (~16 ms) relative to when the SSE frame arrived.
3. Batch panels, abort handling, history snapshotting, VRAM polling, and prefix logic are all unchanged in behaviour.
4. The UI input field and VRAM badge remain responsive during a full 8-panel streaming run with a fast model.
5. On slow models (≤5 tok/s), behaviour is indistinguishable from the current code (RAF fires with at most one token per frame — no visible difference, no regression).
