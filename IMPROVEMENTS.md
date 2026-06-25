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
