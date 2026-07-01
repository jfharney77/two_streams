import os
import time
import json

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import httpx

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:latest")

_cors_env = os.getenv("CORS_ORIGINS", "*")
if _cors_env == "*":
    _cors_origins = ["*"]
    _cors_credentials = False  # wildcard + credentials is invalid per CORS spec
else:
    _cors_origins = [o.strip() for o in _cors_env.split(",") if o.strip()]
    _cors_credentials = True

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


class HistoryMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str
    history: list[HistoryMessage] = []
    model: str | None = None
    prefix: str | None = None


def _build_messages(req: ChatRequest) -> list[dict]:
    """Build the Ollama /api/chat messages array from a request.

    A non-empty per-panel prefix is prepended as a persistent {role: system}
    instruction so it conditions every turn — not merged into the user text,
    which would drop out of context on turns after the first.
    """
    messages: list[dict] = []
    if req.prefix and req.prefix.strip():
        messages.append({"role": "system", "content": req.prefix})
    messages.extend({"role": m.role, "content": m.content} for m in req.history)
    messages.append({"role": "user", "content": req.message})
    return messages


@app.get("/health")
async def health():
    return {"status": "ok", "model": OLLAMA_MODEL, "ollama_url": OLLAMA_BASE_URL}


@app.get("/models")
async def models():
    """Return available Ollama models from /api/tags."""
    url = f"{OLLAMA_BASE_URL}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            names = [m["name"] for m in data.get("models", [])]
            return {"models": names, "default": OLLAMA_MODEL}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Cannot reach Ollama: {e}")


@app.get("/stats")
async def stats():
    """Query Ollama /api/ps for current VRAM usage."""
    url = f"{OLLAMA_BASE_URL}/api/ps"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            models = data.get("models", [])
            total_vram = sum(m.get("size_vram", 0) for m in models)
            total_size = sum(m.get("size", 0) for m in models)
            return {
                "vram_bytes": total_vram,
                "vram_mb": round(total_vram / (1024 * 1024), 1),
                "total_size_mb": round(total_size / (1024 * 1024), 1),
                "models": [
                    {
                        "name": m.get("name"),
                        "vram_mb": round(m.get("size_vram", 0) / (1024 * 1024), 1),
                        "context_length": m.get("context_length", 0),
                    }
                    for m in models
                ],
            }
    except Exception as e:
        return {"error": str(e), "vram_bytes": 0, "vram_mb": 0}


@app.post("/chat/batch")
async def chat_batch(req: ChatRequest, request: Request):
    """Return full response as one JSON, but stream internally to capture true TTFT."""
    url = f"{OLLAMA_BASE_URL}/api/chat"
    messages = _build_messages(req)
    payload = {"model": req.model or OLLAMA_MODEL, "messages": messages, "stream": True}

    t_start = time.perf_counter()
    first_token_time = None
    tokens: list[str] = []

    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("message", {}).get("content", "")
                    if token and first_token_time is None:
                        first_token_time = time.perf_counter()
                    tokens.append(token)
                    # If the browser aborted, stop consuming from Ollama. Exiting
                    # the `async with client.stream(...)` block closes the
                    # connection, so Ollama terminates this generation instead of
                    # finishing it and competing with the next request's metrics.
                    if await request.is_disconnected():
                        break
    except httpx.ConnectError as exc:
        raise HTTPException(status_code=502, detail=f"Cannot reach Ollama at {OLLAMA_BASE_URL}: {exc}")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail=f"Ollama at {OLLAMA_BASE_URL} timed out after 120 s")
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Ollama returned {exc.response.status_code}: {exc.response.text[:200]}")

    t_end = time.perf_counter()
    if first_token_time is None:
        first_token_time = t_end

    ttlt = round((t_end - t_start) * 1000, 1)
    internal_ttft = round((first_token_time - t_start) * 1000, 1)

    return {
        "response": "".join(tokens),
        # The client receives nothing until the full response arrives, so its
        # true time-to-first-token equals the time-to-last-token.
        "client_ttft_ms": ttlt,
        # When Ollama internally generated its first token — informational only.
        "internal_ttft_ms": internal_ttft,
        "time_to_last_token_ms": ttlt,
    }


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, request: Request):
    """Stream tokens from Ollama, prepending timing metadata as SSE."""
    url = f"{OLLAMA_BASE_URL}/api/chat"
    messages = _build_messages(req)
    payload = {"model": req.model or OLLAMA_MODEL, "messages": messages, "stream": True}

    # Probe Ollama before committing to StreamingResponse so pre-stream
    # errors can return a real HTTP error status instead of a silent 200.
    try:
        async with httpx.AsyncClient(timeout=5.0) as probe:
            r = await probe.get(f"{OLLAMA_BASE_URL}/api/tags")
            r.raise_for_status()
    except httpx.ConnectError as exc:
        raise HTTPException(status_code=502, detail=f"Cannot reach Ollama at {OLLAMA_BASE_URL}: {exc}")
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail=f"Ollama at {OLLAMA_BASE_URL} timed out")
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=502, detail=f"Ollama returned {exc.response.status_code}")

    async def generate():
        t_start = time.perf_counter()
        first_token_time = None

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        chunk = json.loads(line)
                        token = chunk.get("message", {}).get("content", "")

                        now = time.perf_counter()
                        if first_token_time is None:
                            first_token_time = now

                        event_data = {
                            "token": token,
                            "done": chunk.get("done", False),
                            "time_to_first_token_ms": round(
                                (first_token_time - t_start) * 1000, 1
                            ),
                            "time_to_last_token_ms": round((now - t_start) * 1000, 1),
                        }
                        yield f"data: {json.dumps(event_data)}\n\n"

                        # Browser aborted (e.g. a new prompt was submitted).
                        # Breaking exits the `client.stream(...)` context, closing
                        # the connection to Ollama so it stops generating and frees
                        # the GPU for the next request instead of orphaning work.
                        if await request.is_disconnected():
                            yield f"data: {json.dumps({'done': True, 'cancelled': True})}\n\n"
                            break
        except Exception as exc:
            yield f"data: {json.dumps({'error': str(exc), 'done': True})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")
