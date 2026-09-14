#!/usr/bin/env python3
"""Reproduce a UI run from the command line and save it like the UI does.

Sends the same prompt to N panels (first half /chat/batch, second half
/chat/stream) in concurrent and/or sequential mode, polls /stats every 500 ms
during each run, POSTs the result to /runs, and prints a Markdown table.

Usage (backend running, from the project root):
    backend/venv/bin/python scripts/reference_run.py --panels 4 --model qwen2.5:latest
"""

import argparse
import asyncio
import json
import statistics
import sys
from datetime import datetime, timezone

import httpx


async def run_panel(client: httpx.AsyncClient, i: int, n: int, body: dict) -> dict:
    kind = "batch" if i < n // 2 else "stream"
    result = {"index": i, "kind": kind, "status": "completed"}
    try:
        if kind == "batch":
            resp = await client.post("/chat/batch", json=body)
            data = resp.json()
            if resp.status_code != 200:
                return {**result, "status": "error", "error": data.get("detail")}
            s = data["summary"]
            return {**result, "ttft_ms": data["client_ttft_ms"], "ttlt_ms": data["time_to_last_token_ms"],
                    "server_ttft_ms": s["server_ttft_ms"], "summary": s}
        async with client.stream("POST", "/chat/stream", json=body) as resp:
            last = None
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                last = json.loads(line[6:])
                if last.get("error"):
                    return {**result, "status": "error", "error": last["error"]}
            s = last.get("summary") if last else None
            if not s:
                return {**result, "status": "error", "error": "stream ended without a summary"}
            return {**result, "ttft_ms": s["server_ttft_ms"], "ttlt_ms": s["server_ttlt_ms"],
                    "server_ttft_ms": s["server_ttft_ms"], "summary": s}
    except httpx.HTTPError as exc:
        return {**result, "status": "error", "error": repr(exc)}


async def poll_stats(client: httpx.AsyncClient, samples: list, stop: asyncio.Event):
    while not stop.is_set():
        try:
            data = (await client.get("/stats")).json()
            gpu = data["gpu"] if data["gpu"].get("available") else {}
            res = data["ollama_resident"] if data["ollama_resident"].get("available") else {}
            samples.append({
                "t": gpu.get("sampled_at_ms", data["sampled_at_ms"]),
                "gpuUtil": gpu.get("utilization_pct"),
                "gpuMem": gpu.get("memory_used_mb"),
                "residentMb": res.get("vram_mb"),
                "models": [m["name"] for m in res.get("models", [])] if res else None,
            })
        except httpx.HTTPError:
            pass
        try:
            await asyncio.wait_for(stop.wait(), 0.5)
        except TimeoutError:
            pass


async def one_run(client, prompt, model, n, mode) -> dict:
    body = {"message": prompt, "model": model, "history": []}
    samples: list = []
    stop = asyncio.Event()
    poller = asyncio.create_task(poll_stats(client, samples, stop))
    started_at = datetime.now(timezone.utc).isoformat()
    if mode == "concurrent":
        panels = await asyncio.gather(*(run_panel(client, i, n, body) for i in range(n)))
    else:
        panels = [await run_panel(client, i, n, body) for i in range(n)]
    stop.set()
    await poller
    record = {"prompt": prompt, "model": model, "panel_count": n, "mode": mode, "started_at": started_at,
              "panels": list(panels), "telemetry": samples, "load_events": [],
              "client": {"user_agent": "scripts/reference_run.py"}}
    saved = (await client.post("/runs", json=record)).json()
    record["saved"] = saved.get("saved")
    return record


def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(statistics.mean(xs)) if xs else None


def table(records) -> str:
    rows = ["| Mode | N | Stream TTFT (mean) | Stream TTLT (mean) | Batch full response (mean) | Batch server first token (mean) | Max in flight | Cold loads | Peak GPU util | Completed | Artifact |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in records:
        ok = [p for p in r["panels"] if p["status"] == "completed"]
        st = [p for p in ok if p["kind"] == "stream"]
        ba = [p for p in ok if p["kind"] == "batch"]
        util = [s["gpuUtil"] for s in r["telemetry"] if s["gpuUtil"] is not None]
        rows.append(
            f"| {r['mode']} | {r['panel_count']} | {mean(p['ttft_ms'] for p in st)} ms | {mean(p['ttlt_ms'] for p in st)} ms"
            f" | {mean(p['ttlt_ms'] for p in ba)} ms | {mean(p['server_ttft_ms'] for p in ba)} ms"
            f" | {max((p['summary']['inflight_at_start'] for p in ok), default='-')}"
            f" | {sum(1 for p in ok if p['summary']['cold_load'])}"
            f" | {max(util) if util else '-'}% | {len(ok)}/{r['panel_count']} | `{r['saved']}` |"
        )
    return "\n".join(rows)


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", default="http://localhost:8001")
    ap.add_argument("--model", default=None)
    ap.add_argument("--panels", type=int, default=4, choices=[2, 4, 6, 8])
    ap.add_argument("--modes", default="sequential,concurrent")
    ap.add_argument("--prompt", default="In three sentences, explain why the sky is blue.")
    args = ap.parse_args()

    async with httpx.AsyncClient(base_url=args.backend, timeout=300) as client:
        health = (await client.get("/health")).json()
        model = args.model or health["model"]
        # Warm-up so a cold model load doesn't land inside the first measured run.
        await client.post("/chat/batch", json={"message": "Reply with OK.", "model": model})
        records = [await one_run(client, args.prompt, model, args.panels, m) for m in args.modes.split(",")]
    print(f"Model: {model}  Prompt: {args.prompt!r}\n")
    print(table(records))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
