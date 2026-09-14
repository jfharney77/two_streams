"""Streaming parser, batch timings, and every upstream failure mode."""

import json

import httpx
import pytest

import main
from conftest import chat_chunk, final_chunk, parse_sse

BODY = {"message": "hi", "model": "fake"}


async def stream_frames(client) -> list[dict]:
    resp = await client.post("/chat/stream", json=BODY)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    return parse_sse(resp.text)


# ── streaming happy path ─────────────────────────────────────────────────────


async def test_stream_frames_carry_token_done_and_timings(fake_ollama, client):
    frames = await stream_frames(client)

    assert [f["token"] for f in frames] == ["Hello", ", ", "world", ""]
    assert [f["done"] for f in frames] == [False, False, False, True]
    for f in frames:
        assert set(f) >= {"token", "done", "time_to_first_token_ms", "time_to_last_token_ms"}
        assert "error" not in f


async def test_stream_timings_are_monotonic(fake_ollama, client):
    frames = await stream_frames(client)

    ttlts = [f["time_to_last_token_ms"] for f in frames]
    assert ttlts == sorted(ttlts)
    assert all(t >= 0 for t in ttlts)
    # TTFT is fixed once the first token lands and never exceeds the rolling TTLT.
    ttfts = {f["time_to_first_token_ms"] for f in frames}
    assert len(ttfts) == 1
    assert frames[0]["time_to_first_token_ms"] <= min(ttlts)


async def test_stream_ttft_waits_for_first_non_empty_token(fake_ollama, client):
    fake_ollama.set_chunks([chat_chunk(""), chat_chunk("A"), final_chunk()])
    frames = await stream_frames(client)

    assert frames[0]["time_to_first_token_ms"] is None
    assert frames[1]["time_to_first_token_ms"] is not None


async def test_stream_final_frame_has_summary(fake_ollama, client):
    frames = await stream_frames(client)
    summary = frames[-1]["summary"]

    assert summary["server_ttft_ms"] == frames[-1]["time_to_first_token_ms"]
    assert summary["server_ttlt_ms"] == frames[-1]["time_to_last_token_ms"]
    assert summary["inflight_at_start"] == 1
    assert isinstance(summary["received_at_ms"], int)
    assert summary["ollama"] == {
        "load_ms": 20.0,
        "prompt_eval_ms": 80.0,
        "prompt_eval_count": 12,
        "eval_ms": 600.0,
        "eval_count": 3,
        "total_ms": 900.0,
    }
    assert summary["cold_load"] is False
    assert "summary" not in frames[0]


async def test_stream_flags_cold_model_load(fake_ollama, client):
    fake_ollama.set_chunks([chat_chunk("A"), final_chunk(load_duration=4_200_000_000)])
    frames = await stream_frames(client)

    assert frames[-1]["summary"]["cold_load"] is True
    assert frames[-1]["summary"]["ollama"]["load_ms"] == 4200.0


async def test_stream_sends_messages_with_prefix_and_history(fake_ollama, client):
    await client.post(
        "/chat/stream",
        json={
            "message": "again",
            "prefix": "Be brief",
            "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}],
        },
    )
    sent = fake_ollama.requests[0]
    assert sent["path"] == "/api/chat"
    assert sent["json"]["stream"] is True
    assert sent["json"]["model"] == main.OLLAMA_MODEL
    assert [m["role"] for m in sent["json"]["messages"]] == ["system", "user", "assistant", "user"]


async def test_inflight_counter_returns_to_zero(fake_ollama, client):
    await stream_frames(client)
    fake_ollama.status = 500
    await stream_frames(client)
    assert main._inflight == 0


# ── streaming failure modes: each ends with exactly one clean error frame ───


def assert_single_error_frame(frames: list[dict], needle: str):
    errors = [f for f in frames if "error" in f]
    assert len(errors) == 1, frames
    assert frames[-1] is errors[0], "the error frame must be the last frame"
    assert frames[-1]["done"] is True
    assert needle in frames[-1]["error"]


async def test_stream_ollama_unreachable(fake_ollama, client):
    fake_ollama.connect_error = True
    frames = await stream_frames(client)

    assert frames == [frames[-1]]
    assert_single_error_frame(frames, "Cannot reach Ollama")


async def test_stream_truncated_before_done(fake_ollama, client):
    fake_ollama.set_chunks([chat_chunk("Hel"), chat_chunk("lo")])
    frames = await stream_frames(client)

    assert [f.get("token") for f in frames[:-1]] == ["Hel", "lo"]
    assert_single_error_frame(frames, "truncated")


async def test_stream_connection_drops_mid_response(fake_ollama, client):
    fake_ollama.set_chunks([chat_chunk("Hel")])
    fake_ollama.fail_with = httpx.RemoteProtocolError("peer closed connection without sending complete message body")
    frames = await stream_frames(client)

    assert frames[0]["token"] == "Hel"
    assert_single_error_frame(frames, "failed mid-response")


async def test_stream_malformed_json_line_mid_stream(fake_ollama, client):
    fake_ollama.lines = [json.dumps(chat_chunk("Hel")), '{"message": {"content": "lo"', json.dumps(final_chunk())]
    frames = await stream_frames(client)

    assert frames[0]["token"] == "Hel"
    assert_single_error_frame(frames, "Malformed JSON")


async def test_stream_non_object_json_line(fake_ollama, client):
    fake_ollama.lines = ["[1, 2]"]
    frames = await stream_frames(client)
    assert_single_error_frame(frames, "Unexpected chunk")


async def test_stream_model_not_found(fake_ollama, client):
    fake_ollama.status = 404
    fake_ollama.error_body = json.dumps({"error": "model 'nope' not found"})
    frames = await stream_frames(client)

    assert frames == [frames[-1]]
    assert_single_error_frame(frames, "model 'nope' not found")
    assert "404" in frames[-1]["error"]


async def test_stream_error_object_mid_stream(fake_ollama, client):
    fake_ollama.set_chunks([chat_chunk("A"), {"error": "out of memory"}])
    frames = await stream_frames(client)
    assert_single_error_frame(frames, "out of memory")


async def test_stream_upstream_timeout(fake_ollama, client, monkeypatch):
    def timeout_handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    monkeypatch.setattr(main, "_transport", httpx.MockTransport(timeout_handler))
    frames = await stream_frames(client)
    assert_single_error_frame(frames, "timed out")


# ── batch endpoint ───────────────────────────────────────────────────────────


async def test_batch_returns_response_and_timing_fields(fake_ollama, client):
    resp = await client.post("/chat/batch", json=BODY)
    assert resp.status_code == 200
    data = resp.json()

    assert data["response"] == "Hello, world"
    # The client's first visible token is the last one.
    assert data["client_ttft_ms"] == data["time_to_last_token_ms"]
    assert 0 <= data["internal_ttft_ms"] <= data["time_to_last_token_ms"]
    summary = data["summary"]
    assert summary["server_ttlt_ms"] == data["time_to_last_token_ms"]
    assert summary["server_ttft_ms"] == data["internal_ttft_ms"]
    assert summary["inflight_at_start"] == 1
    assert summary["ollama"]["eval_count"] == 3
    assert isinstance(summary["received_at_ms"], int)


@pytest.mark.parametrize(
    "setup, status, needle",
    [
        (lambda f: setattr(f, "connect_error", True), 502, "Cannot reach Ollama"),
        (lambda f: (setattr(f, "status", 404), setattr(f, "error_body", '{"error": "model \'nope\' not found"}')), 502, "not found"),
        (lambda f: f.set_chunks([chat_chunk("Hel")]), 502, "truncated"),
        (lambda f: setattr(f, "lines", ['{"broken"']), 502, "Malformed JSON"),
    ],
    ids=["unreachable", "model-not-found", "truncated", "malformed-json"],
)
async def test_batch_failure_modes_return_http_errors(fake_ollama, client, setup, status, needle):
    setup(fake_ollama)
    resp = await client.post("/chat/batch", json=BODY)
    assert resp.status_code == status
    assert needle in resp.json()["detail"]


# ── parser unit ──────────────────────────────────────────────────────────────


def test_ollama_metrics_tolerates_missing_fields():
    assert main._ollama_metrics({"done": True}) == {
        "load_ms": None,
        "prompt_eval_ms": None,
        "prompt_eval_count": None,
        "eval_ms": None,
        "eval_count": None,
        "total_ms": None,
    }


def test_upstream_error_uses_ollama_error_field_or_raw_body():
    assert str(main._upstream_error(404, '{"error": "missing"}')) == "Ollama returned 404: missing"
    assert str(main._upstream_error(500, "<html>boom")) == "Ollama returned 500: <html>boom"


# ── /stats ───────────────────────────────────────────────────────────────────


def test_parse_nvidia_smi_line():
    assert main._parse_nvidia_smi_line("0, NVIDIA GeForce RTX 4060 Laptop GPU, 6051, 8188, 77\n") == {
        "index": 0,
        "name": "NVIDIA GeForce RTX 4060 Laptop GPU",
        "memory_used_mb": 6051.0,
        "memory_total_mb": 8188.0,
        "utilization_pct": 77.0,
    }
    assert main._parse_nvidia_smi_line("0, GPU, 100, 200, [N/A]")["utilization_pct"] is None
    assert main._parse_nvidia_smi_line("garbage") is None


async def test_stats_labels_resident_memory_and_gpu_separately(client, monkeypatch):
    def ps_handler(request):
        assert request.url.path == "/api/ps"
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen", "size": 2 * 1024**3, "size_vram": 1024**3, "context_length": 4096}]},
        )

    monkeypatch.setattr(main, "_transport", httpx.MockTransport(ps_handler))
    monkeypatch.setattr(
        main.gpu_sampler,
        "snapshot",
        lambda: {"available": True, "source": main.GPU_SOURCE, "memory_used_mb": 100.0, "sampled_at_ms": 1},
    )
    data = (await client.get("/stats")).json()

    resident = data["ollama_resident"]
    assert resident["available"] is True
    assert "api/ps" in resident["source"]
    assert resident["vram_mb"] == 1024.0
    assert resident["models"][0]["name"] == "qwen"
    assert data["gpu"]["source"].startswith("nvidia-smi")
    assert isinstance(data["sampled_at_ms"], int)


async def test_stats_reports_unreachable_ollama_without_failing(client, fake_ollama, monkeypatch):
    fake_ollama.connect_error = True
    monkeypatch.setattr(main.gpu_sampler, "snapshot", lambda: {"available": False, "error": "no gpu"})
    resp = await client.get("/stats")

    assert resp.status_code == 200
    assert resp.json()["ollama_resident"]["available"] is False
    assert "error" in resp.json()["ollama_resident"]


# ── /runs export ─────────────────────────────────────────────────────────────


RUN = {
    "prompt": "Why is the sky blue?",
    "model": "qwen2.5:latest",
    "panel_count": 2,
    "mode": "sequential",
    "started_at": "2026-09-13T12:00:00Z",
    "panels": [
        {"index": 0, "kind": "batch", "status": "completed", "ttft_ms": 900.0, "ttlt_ms": 900.0, "server_ttft_ms": 120.0},
        {"index": 1, "kind": "stream", "status": "cancelled"},
    ],
}


async def test_save_run_writes_json_artifact(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path / "runs")
    resp = await client.post("/runs", json=RUN)
    assert resp.status_code == 200
    saved = resp.json()["saved"]
    assert saved.endswith("-sequential-2p.json")

    record = json.loads((tmp_path / "runs" / saved).read_text())
    assert record["schema"] == "two_streams.run/1"
    assert record["prompt"] == RUN["prompt"]
    assert record["model"] == "qwen2.5:latest"
    assert record["panel_count"] == 2
    assert record["mode"] == "sequential"
    assert record["panels"][0]["ttlt_ms"] == 900.0
    assert record["panels"][1]["status"] == "cancelled"
    assert "backend" in record

    second = (await client.post("/runs", json=RUN)).json()["saved"]
    assert second != saved
    assert (await client.get("/runs")).json()["runs"][0] in {saved, second}


async def test_save_run_rejects_unknown_mode(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RUNS_DIR", tmp_path)
    resp = await client.post("/runs", json={**RUN, "mode": "parallel-ish"})
    assert resp.status_code == 422
    assert list(tmp_path.iterdir()) == []
