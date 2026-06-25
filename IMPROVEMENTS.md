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
