"""Shared fixtures: a fake Ollama behind httpx.MockTransport, and an ASGI client."""

import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import main  # noqa: E402


def chat_chunk(content: str, done: bool = False, **extra) -> dict:
    chunk = {"model": "fake", "message": {"role": "assistant", "content": content}, "done": done}
    chunk.update(extra)
    return chunk


def final_chunk(**overrides) -> dict:
    """The shape Ollama sends last: empty content plus durations in nanoseconds."""
    fields = {
        "done_reason": "stop",
        "total_duration": 900_000_000,
        "load_duration": 20_000_000,
        "prompt_eval_count": 12,
        "prompt_eval_duration": 80_000_000,
        "eval_count": 3,
        "eval_duration": 600_000_000,
    }
    fields.update(overrides)
    return chat_chunk("", done=True, **fields)


class LineStream(httpx.AsyncByteStream):
    """Yields NDJSON lines one by one, optionally failing after them."""

    def __init__(self, lines: list[str], fail_with: Exception | None = None):
        self.lines = lines
        self.fail_with = fail_with
        self.closed = False

    async def __aiter__(self):
        for line in self.lines:
            yield (line + "\n").encode()
        if self.fail_with is not None:
            raise self.fail_with

    async def aclose(self):
        self.closed = True


class FakeOllama:
    """Scripted stand-in for Ollama's /api/chat.

    Set `lines` (raw NDJSON lines), `status`/`error_body` for an HTTP error, or
    `connect_error` to simulate Ollama being unreachable.
    """

    def __init__(self):
        self.lines: list[str] = [
            json.dumps(chat_chunk("Hello")),
            json.dumps(chat_chunk(", ")),
            json.dumps(chat_chunk("world")),
            json.dumps(final_chunk()),
        ]
        self.status = 200
        self.error_body = ""
        self.connect_error = False
        self.fail_with: Exception | None = None
        self.requests: list[dict] = []
        self.streams: list[LineStream] = []

    def set_chunks(self, chunks: list[dict]):
        self.lines = [json.dumps(c) for c in chunks]

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.connect_error:
            raise httpx.ConnectError("Connection refused", request=request)
        self.requests.append({"path": request.url.path, "json": json.loads(request.content or b"{}")})
        if self.status != 200:
            return httpx.Response(self.status, text=self.error_body)
        stream = LineStream(self.lines, self.fail_with)
        self.streams.append(stream)
        return httpx.Response(200, stream=stream, headers={"content-type": "application/x-ndjson"})


@pytest.fixture
def fake_ollama(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(main, "_transport", httpx.MockTransport(fake.handler))
    return fake


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


def parse_sse(body: str) -> list[dict]:
    frames = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        assert block.startswith("data: "), f"not an SSE data frame: {block!r}"
        frames.append(json.loads(block[len("data: "):]))
    return frames
