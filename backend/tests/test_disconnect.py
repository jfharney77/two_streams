"""Client disconnect must close the upstream Ollama connection.

These tests use real sockets: uvicorn serves the app, and a raw asyncio server
plays Ollama, emitting a token every 50 ms for up to 30 s and recording the
moment its client (our backend) hangs up. Ollama stops generating when that
connection closes, so "upstream closed promptly" is what "no generation left
running on the GPU" means from this side of the wire.
"""

import asyncio
import json
import socket
import time

import httpx
import pytest
import uvicorn

import main
from conftest import chat_chunk

UPSTREAM_CLOSE_DEADLINE_S = 2.0


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SlowOllama:
    """Streams chunked NDJSON forever-ish; records when the backend disconnects."""

    def __init__(self, first_token_delay: float = 0.0):
        self.first_token_delay = first_token_delay
        self.connected = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.disconnected_at: float | None = None
        self.tokens_sent = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        head = await reader.readuntil(b"\r\n\r\n")
        length = 0
        for line in head.decode().split("\r\n"):
            if line.lower().startswith("content-length:"):
                length = int(line.split(":", 1)[1])
        await reader.readexactly(length)
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nTransfer-Encoding: chunked\r\n\r\n"
        )
        await writer.drain()
        self.connected.set()

        async def watch_eof():
            await reader.read()  # returns b"" when the backend closes its side
            self.disconnected_at = time.monotonic()
            self.disconnected.set()

        watcher = asyncio.create_task(watch_eof())
        try:
            try:
                await asyncio.wait_for(self.disconnected.wait(), self.first_token_delay)
            except TimeoutError:
                pass
            deadline = time.monotonic() + 30
            while not self.disconnected.is_set() and time.monotonic() < deadline:
                data = (json.dumps(chat_chunk("tok ")) + "\n").encode()
                writer.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                await writer.drain()
                self.tokens_sent += 1
                try:
                    await asyncio.wait_for(self.disconnected.wait(), 0.05)
                except TimeoutError:
                    pass
        except (ConnectionError, OSError):
            pass
        finally:
            watcher.cancel()
            writer.close()


@pytest.fixture
async def servers(monkeypatch):
    """Yield a factory that starts SlowOllama + uvicorn(app) and returns (ollama, base_url)."""
    started = []

    async def start(first_token_delay: float = 0.0):
        ollama = SlowOllama(first_token_delay)
        upstream = await asyncio.start_server(ollama.handle, "127.0.0.1", 0)
        up_port = upstream.sockets[0].getsockname()[1]
        monkeypatch.setattr(main, "OLLAMA_BASE_URL", f"http://127.0.0.1:{up_port}")
        monkeypatch.setattr(main, "_transport", None)

        port = free_port()
        server = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning"))
        task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        started.append((upstream, server, task))
        return ollama, f"http://127.0.0.1:{port}"

    yield start

    for upstream, server, task in started:
        server.should_exit = True
        await task
        upstream.close()


async def assert_upstream_closed_promptly(ollama: SlowOllama, client_closed_at: float):
    await asyncio.wait_for(ollama.disconnected.wait(), timeout=UPSTREAM_CLOSE_DEADLINE_S)
    assert ollama.disconnected_at - client_closed_at < UPSTREAM_CLOSE_DEADLINE_S
    # Give the backend a moment to unwind its bookkeeping.
    for _ in range(50):
        if main._inflight == 0:
            break
        await asyncio.sleep(0.02)
    assert main._inflight == 0


async def test_stream_disconnect_mid_generation_closes_upstream(servers):
    ollama, base = await servers()
    async with httpx.AsyncClient(base_url=base, timeout=10) as client:
        async with client.stream("POST", "/chat/stream", json={"message": "hi"}) as resp:
            frames = 0
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    frames += 1
                if frames == 3:
                    break
        closed_at = time.monotonic()

    await assert_upstream_closed_promptly(ollama, closed_at)
    tokens_at_close = ollama.tokens_sent
    await asyncio.sleep(0.3)
    assert ollama.tokens_sent == tokens_at_close, "upstream kept generating after disconnect"


async def test_stream_disconnect_before_first_token_closes_upstream(servers):
    ollama, base = await servers(first_token_delay=30)
    async with httpx.AsyncClient(base_url=base, timeout=10) as client:
        async with client.stream("POST", "/chat/stream", json={"message": "hi"}):
            await asyncio.wait_for(ollama.connected.wait(), timeout=2)
        closed_at = time.monotonic()

    await assert_upstream_closed_promptly(ollama, closed_at)
    assert ollama.tokens_sent == 0


async def test_batch_disconnect_closes_upstream(servers):
    ollama, base = await servers()
    async with httpx.AsyncClient(base_url=base, timeout=10) as client:
        request = asyncio.create_task(client.post("/chat/batch", json={"message": "hi"}))
        await asyncio.wait_for(ollama.connected.wait(), timeout=2)
        await asyncio.sleep(0.2)
        request.cancel()  # like closing the tab: the socket goes away mid-request
        with pytest.raises(asyncio.CancelledError):
            await request
    closed_at = time.monotonic()

    await assert_upstream_closed_promptly(ollama, closed_at)
