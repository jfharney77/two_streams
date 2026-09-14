# Spec 03: Streaming Error Visibility

## Problem

In `/chat/stream`, `resp.raise_for_status()` is called inside the `generate()` async generator
(main.py:99). By the time `generate()` yields its first chunk, FastAPI has already sent `200 OK`
headers to the client. If Ollama returns 4xx or 5xx, the exception is raised after headers are
committed. The client receives a `200` with a broken or empty body — no error is surfaced. The
frontend's `catch` block never fires; the streaming panel silently shows nothing or hangs.

## Goal

Errors from Ollama during a stream are visible to the user in the affected panel.

## Approach

Split the connection phase from the streaming phase. Establish the Ollama connection and validate
the response status *before* returning `StreamingResponse`. If the connection fails, raise an
`HTTPException` (which FastAPI can still convert to a proper error response because headers haven't
been sent yet). Only after a successful handshake is `StreamingResponse` returned.

For errors that occur mid-stream (after headers are committed), emit a special SSE error event that
the frontend can detect and display.

## Backend Changes (`backend/main.py`)

```python
from fastapi import FastAPI, HTTPException

@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    url = f"{OLLAMA_BASE_URL}/api/generate"
    payload = {"model": OLLAMA_MODEL, "prompt": req.message, "stream": True}

    # Validate connection before committing to StreamingResponse
    client = httpx.AsyncClient(timeout=120.0)
    try:
        resp = await client.send(
            client.build_request("POST", url, json=payload),
            stream=True,
        )
        resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        await client.aclose()
        raise HTTPException(status_code=502, detail=f"Ollama error: {e.response.status_code}")
    except Exception as e:
        await client.aclose()
        raise HTTPException(status_code=502, detail=str(e))

    async def generate():
        try:
            async for line in resp.aiter_lines():
                if not line:
                    continue
                try:
                    chunk = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # ... existing token/timing logic ...
                yield f"data: {json.dumps(event_data)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e), 'done': True})}\n\n"
        finally:
            await resp.aclose()
            await client.aclose()

    return StreamingResponse(generate(), media_type="text/event-stream")
```

## Frontend Changes (`frontend/src/App.jsx`)

In the SSE parsing loop, check for an `error` field in the payload:

```js
const payload = JSON.parse(line.slice(6))
if (payload.error) {
  updatePanel(i, (p) => {
    const msgs = [...p.messages]
    msgs[msgs.length - 1] = { role: 'assistant', text: `Error: ${payload.error}` }
    return { messages: msgs }
  })
  break
}
```

## Acceptance Criteria

- If Ollama is unreachable when the stream is initiated, the panel displays an error message (not
  a silent hang or empty response).
- If Ollama returns a non-200 before the first token, the client receives a proper HTTP error (not
  a 200 with empty body).
- Mid-stream errors (after tokens have started arriving) display an error appended to the partial
  response already shown.
- Batch panels are unaffected.
