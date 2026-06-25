# Spec 04: Batch Endpoint Error Handling

## Problem

`/chat/batch` has no try/except (main.py:66-84). Any failure — Ollama unreachable, non-200
response, timeout, malformed JSON — propagates as an unhandled exception. FastAPI converts this
to a raw 500 with a Python traceback in the response body. The frontend's `.catch()` receives a
generic network error with no useful message, and the panel displays `Error: Failed to fetch` or
similar noise.

## Goal

Batch endpoint failures return a structured JSON error response with a meaningful message and an
appropriate HTTP status code.

## Backend Changes (`backend/main.py`)

```python
from fastapi import FastAPI, HTTPException

@app.post("/chat/batch")
async def chat_batch(req: ChatRequest):
    url = f"{OLLAMA_BASE_URL}/api/generate"
    payload = {"model": OLLAMA_MODEL, "prompt": req.message, "stream": False}

    t_start = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail="Ollama request timed out")
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=502, detail=f"Ollama returned {e.response.status_code}")
    except httpx.ConnectError:
        raise HTTPException(status_code=502, detail=f"Cannot connect to Ollama at {OLLAMA_BASE_URL}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

    t_end = time.perf_counter()
    data = resp.json()

    return {
        "response": data.get("response", ""),
        "time_to_first_token_ms": round((t_end - t_start) * 1000, 1),
        "time_to_last_token_ms": round((t_end - t_start) * 1000, 1),
    }
```

Note: TTFT measurement is superseded by Spec 01; this spec only addresses error handling. Both
specs should be applied together.

## Frontend Changes

None required. The existing `.catch()` in `handleSubmit` already displays `Error: {err.message}`
when a non-2xx response is received. With a proper HTTP error response, the message will be
meaningful instead of a generic network error.

Optionally, parse the error detail from the JSON body for a cleaner display:

```js
.then((r) => {
  if (!r.ok) return r.json().then((e) => Promise.reject(new Error(e.detail || r.statusText)))
  return r.json()
})
```

## Acceptance Criteria

- If Ollama is unreachable, batch panels show "Cannot connect to Ollama at http://..."
- If Ollama times out, batch panels show "Ollama request timed out"
- If Ollama returns a non-200, batch panels show "Ollama returned 503" (or whatever status)
- Server never returns a Python traceback in the response body
- Streaming panels are unaffected
