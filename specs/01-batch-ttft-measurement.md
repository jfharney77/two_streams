# Spec 01: Accurate Batch TTFT Measurement

## Problem

`/chat/batch` returns `time_to_first_token_ms == time_to_last_token_ms` (main.py:82-83). Both
values are just total wall-clock time because the batch endpoint waits for the full response before
returning. The TTFT displayed in the Batch panels is therefore meaningless — it's always identical
to TTLT, making the core batch-vs-stream comparison misleading.

## Goal

Batch panels show a real TTFT that reflects when Ollama produced the first token, even though the
full response is buffered server-side before being returned to the client.

## Approach

Use Ollama's streaming API internally on the backend to capture the time of the first chunk, then
buffer all tokens to assemble the complete response before returning it. The client contract stays
unchanged (single JSON response, no SSE).

## Backend Changes (`backend/main.py`)

Replace the `/chat/batch` implementation:

```python
@app.post("/chat/batch")
async def chat_batch(req: ChatRequest):
    url = f"{OLLAMA_BASE_URL}/api/generate"
    payload = {"model": OLLAMA_MODEL, "prompt": req.message, "stream": True}

    t_start = time.perf_counter()
    first_token_time = None
    tokens = []

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("response", "")
                    if token and first_token_time is None:
                        first_token_time = time.perf_counter()
                    tokens.append(token)
                    if chunk.get("done"):
                        break
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"Ollama error: {e.response.status_code}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))

    t_end = time.perf_counter()
    return {
        "response": "".join(tokens),
        "time_to_first_token_ms": round((first_token_time - t_start) * 1000, 1) if first_token_time else None,
        "time_to_last_token_ms": round((t_end - t_start) * 1000, 1),
    }
```

Add `HTTPException` to the FastAPI import.

## Frontend Changes

None required. The response shape is identical. The UI already handles `ttft` and `ttlt` separately.

## Acceptance Criteria

- Batch panels show a TTFT that is strictly less than TTLT for any non-trivial prompt.
- TTLT for batch is still the total wall-clock time (buffer-to-response, not stream-to-client).
- Streaming panels are unaffected.
