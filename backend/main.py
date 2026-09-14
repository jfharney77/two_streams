import asyncio
import logging
import os
import time
import json
from collections.abc import AsyncIterator, Awaitable
from contextlib import aclosing

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import httpx

load_dotenv()

logger = logging.getLogger("two_streams")

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:latest")
OLLAMA_TIMEOUT_S = float(os.getenv("OLLAMA_TIMEOUT_S", "120"))
# Ollama reports load_duration on every request; above this it had to load the
# model into memory, which dwarfs every other timing in the run.
COLD_LOAD_THRESHOLD_MS = 500.0

# Tests swap in an httpx.MockTransport here to play the part of Ollama.
_transport: httpx.AsyncBaseTransport | None = None
# Generations this backend currently has open against Ollama.
_inflight = 0
# How often the batch endpoint checks whether the browser has gone away.
DISCONNECT_POLL_S = 0.1


def _ollama_client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, transport=_transport)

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
        async with _ollama_client(5.0) as client:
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
        async with _ollama_client(5.0) as client:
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


class OllamaError(Exception):
    """An upstream failure, already phrased for display in a panel."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


def _ms(t0: float, t1: float) -> float:
    return round((t1 - t0) * 1000, 1)


def _ollama_metrics(chunk: dict) -> dict:
    """Ollama's own timings from the final `done` chunk (reported in nanoseconds)."""

    def ns_to_ms(key: str):
        value = chunk.get(key)
        return round(value / 1_000_000, 1) if isinstance(value, (int, float)) else None

    return {
        "load_ms": ns_to_ms("load_duration"),
        "prompt_eval_ms": ns_to_ms("prompt_eval_duration"),
        "prompt_eval_count": chunk.get("prompt_eval_count"),
        "eval_ms": ns_to_ms("eval_duration"),
        "eval_count": chunk.get("eval_count"),
        "total_ms": ns_to_ms("total_duration"),
    }


def _upstream_error(status: int, body: str) -> OllamaError:
    try:
        detail = json.loads(body).get("error") or body
    except (ValueError, AttributeError):
        detail = body
    return OllamaError(f"Ollama returned {status}: {str(detail)[:200]}")


async def _ollama_chat(payload: dict, t_received: float) -> AsyncIterator[dict]:
    """Stream one generation from Ollama /api/chat as timed events.

    All timings are measured here, on the backend, relative to `t_received`
    (the moment the endpoint received the browser's request), so browser
    render and event-loop delays never leak into the numbers:

    - time_to_first_token_ms: first non-empty token arrived from Ollama
    - time_to_last_token_ms:  this chunk arrived (the `done` chunk = last token)

    The final event carries a `summary` with both server timings, how many
    generations this backend had open against Ollama when the request
    started, and Ollama's own load/prompt/eval durations.

    Every failure is raised as OllamaError; callers decide how to frame it.
    """
    global _inflight
    _inflight += 1
    inflight_at_start = _inflight
    first_token_time = None
    try:
        async with _ollama_client(OLLAMA_TIMEOUT_S) as client:
            async with client.stream("POST", f"{OLLAMA_BASE_URL}/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode(errors="replace")
                    raise _upstream_error(resp.status_code, body)
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        chunk = json.loads(line)
                    except ValueError:
                        raise OllamaError(f"Malformed JSON from Ollama mid-stream: {line[:120]!r}")
                    if not isinstance(chunk, dict):
                        raise OllamaError(f"Unexpected chunk from Ollama: {line[:120]!r}")
                    if chunk.get("error"):
                        raise OllamaError(f"Ollama error: {chunk['error']}")

                    now = time.perf_counter()
                    token = (chunk.get("message") or {}).get("content") or ""
                    if token and first_token_time is None:
                        first_token_time = now
                    done = bool(chunk.get("done"))
                    event = {
                        "token": token,
                        "done": done,
                        "time_to_first_token_ms": (
                            _ms(t_received, first_token_time) if first_token_time is not None else None
                        ),
                        "time_to_last_token_ms": _ms(t_received, now),
                    }
                    if done:
                        metrics = _ollama_metrics(chunk)
                        event["summary"] = {
                            "server_ttft_ms": event["time_to_first_token_ms"],
                            "server_ttlt_ms": event["time_to_last_token_ms"],
                            "inflight_at_start": inflight_at_start,
                            "ollama": metrics,
                            "cold_load": (metrics["load_ms"] or 0) >= COLD_LOAD_THRESHOLD_MS,
                        }
                    yield event
                    if done:
                        return
                raise OllamaError("Ollama stream ended before the final done chunk (truncated response)")
    except httpx.ConnectError as exc:
        raise OllamaError(f"Cannot reach Ollama at {OLLAMA_BASE_URL}: {exc}")
    except httpx.TimeoutException:
        raise OllamaError(f"Ollama at {OLLAMA_BASE_URL} timed out after {OLLAMA_TIMEOUT_S:g} s", status_code=504)
    except httpx.HTTPError as exc:
        raise OllamaError(f"Connection to Ollama failed mid-response: {exc!r}")
    finally:
        _inflight -= 1


class ClientDisconnected(Exception):
    pass


async def _until_disconnect(request: Request, work: Awaitable):
    """Await `work`, cancelling it as soon as the client disconnects.

    Cancelling unwinds the `client.stream(...)` block inside _ollama_chat, which
    closes the HTTP connection to Ollama; Ollama stops a generation when its
    client connection closes, so the GPU is freed instead of finishing a reply
    nobody will read.
    """
    task = asyncio.ensure_future(work)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=DISCONNECT_POLL_S)
            if done:
                return task.result()
            if await request.is_disconnected():
                raise ClientDisconnected()
    finally:
        if not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


@app.post("/chat/batch")
async def chat_batch(req: ChatRequest, request: Request):
    """Return the full response as one JSON body.

    Ollama is still streamed internally so the server-side first-token time can
    be reported, but the client sees nothing until the last token, so the only
    client-visible timing is time_to_last_token_ms.

    If the client disconnects mid-generation the upstream request is cancelled.
    """
    t_received = time.perf_counter()
    received_at_ms = round(time.time() * 1000)
    payload = {"model": req.model or OLLAMA_MODEL, "messages": _build_messages(req), "stream": True}

    tokens: list[str] = []
    last: dict | None = None

    async def collect():
        nonlocal last
        async with aclosing(_ollama_chat(payload, t_received)) as events:
            async for event in events:
                tokens.append(event["token"])
                last = event

    try:
        await _until_disconnect(request, collect())
    except OllamaError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except ClientDisconnected:
        logger.info("batch client disconnected; cancelled upstream Ollama request")
        return Response(status_code=499)  # nobody is listening; nginx's "client closed request"

    summary = {**last["summary"], "received_at_ms": received_at_ms}
    return {
        "response": "".join(tokens),
        "time_to_last_token_ms": summary["server_ttlt_ms"],
        # Kept for older clients: the client's first visible token IS the last one.
        "client_ttft_ms": summary["server_ttlt_ms"],
        # When Ollama produced its first token; the client never sees this moment.
        "internal_ttft_ms": summary["server_ttft_ms"],
        "summary": summary,
    }


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    """Re-emit Ollama's token stream as SSE frames.

    Every frame is `data: {json}` with `token`, `done`, and rolling server-side
    TTFT/TTLT. The final frame adds `summary`. Any failure — Ollama unreachable,
    unknown model, malformed or truncated stream — ends the stream with a single
    `{"error": ..., "done": true}` frame, so the client never hangs.

    There is deliberately no pre-flight probe: it would add an extra Ollama
    round-trip to stream panels only, skewing the comparison with batch.

    Client disconnect: Starlette's StreamingResponse listens for
    `http.disconnect` and cancels this generator, even while it is waiting on
    Ollama for the first token. `aclosing` guarantees the upstream generator
    is closed at that moment (not whenever it is garbage-collected), which
    closes the connection to Ollama and stops the generation.
    """
    t_received = time.perf_counter()
    received_at_ms = round(time.time() * 1000)
    payload = {"model": req.model or OLLAMA_MODEL, "messages": _build_messages(req), "stream": True}

    async def generate():
        try:
            async with aclosing(_ollama_chat(payload, t_received)) as events:
                async for event in events:
                    if event["done"]:
                        event["summary"]["received_at_ms"] = received_at_ms
                    yield _sse(event)
        except asyncio.CancelledError:
            logger.info("stream client disconnected; cancelled upstream Ollama request")
            raise
        except GeneratorExit:
            logger.info("stream closed early; cancelled upstream Ollama request")
            raise
        except OllamaError as exc:
            yield _sse({"error": str(exc), "done": True})
        except Exception as exc:  # never leave the client waiting on a dead stream
            yield _sse({"error": f"Backend error: {exc!r}", "done": True})

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
