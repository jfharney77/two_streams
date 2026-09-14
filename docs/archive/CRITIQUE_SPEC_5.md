# Critique & Spec 5

## Criticism

**The app's premise is firing N panels "simultaneously" at the same Ollama instance to compare them, but nothing limits or accounts for Ollama's own parallelism cap, so when more panels are launched than Ollama's `OLLAMA_NUM_PARALLEL` slots, the extra requests queue server-side — and the per-panel timings the UI presents as a comparison are then dominated by queue position, not by batch-vs-stream behavior.**

Each panel issues an independent request (`backend/main.py:96-110` for batch, the streaming endpoint similarly), every call opening its own client to the same Ollama server:

```python
async with httpx.AsyncClient(timeout=120.0) as client:
    async with client.stream("POST", url, json=payload) as resp:
```

The frontend launches all panels together for one prompt (`App.jsx:230-235` maps over every panel; `batchPanels`/`streamPanels` split the same `panels` array, up to 8 via the 2/4/6/8 selector). All panels typically use the same model (`payload["model"] = req.model or OLLAMA_MODEL`), so they contend for the *same* Ollama runner.

Ollama only runs a bounded number of requests concurrently (`OLLAMA_NUM_PARALLEL`, commonly 1–4 depending on VRAM); requests beyond that are queued and served FIFO. Nothing in this app sets, detects, or surfaces that cap. The consequences strike exactly the comparison the app exists to make:

1. **Timings measure queue position, not streaming behavior.** With 8 panels and, say, 2 parallel slots, panels 3–8 don't start generating until earlier ones finish. Their measured TTFT/TTLT includes seconds of *waiting in Ollama's queue* — so a "stream" panel that happened to be queued last looks dramatically slower than a "batch" panel that ran first, even though the batch/stream distinction had nothing to do with it. The headline side-by-side numbers become an artifact of launch/queue order.

2. **The effect grows with panel count — the app's own headline feature.** The 2/4/6/8 selector invites users to add panels, but every panel past the parallel cap makes the comparison *more* misleading, not more informative. The one knob the UI foregrounds is the one that most corrupts the measurement.

3. **It's invisible.** There is no indication that panels queued rather than ran concurrently. A user reasonably reads the grid as "these ran at the same time; the timing gap reflects batch vs stream," when it may reflect "this one waited for three others to finish."

This compounds the already-documented TTFT artifact (CRITIQUE_SPEC.md): even with a corrected client-side TTFT, the cross-panel comparison is invalid whenever panel count exceeds Ollama's parallel slots — which is the normal case at 4/6/8 panels on a single consumer GPU.

---

## Spec

### Goal

Ensure the side-by-side timings reflect batch-vs-stream behavior, not Ollama queue position — or, when true concurrency isn't available, make that explicit so users don't misread the result.

### Approach

Detect Ollama's effective parallelism, and either (a) gate panel dispatch to that many at once and report it, or (b) clearly annotate panels that were queued rather than run concurrently, plus measure and display per-panel queue wait separately from generation time.

### Specific Changes

**1. `backend/main.py` — detect and expose the parallel cap.** Read `OLLAMA_NUM_PARALLEL` (and/or probe via Ollama's API) and expose it on `/health` or `/stats`. The frontend uses it to warn when `panelCount > num_parallel`.

**2. Measure queue wait vs generation separately.** Capture the timestamp the request was *sent* and the timestamp generation actually *began* (first token), and report `queue_wait` distinct from `ttft_generation`. The comparison should chart generation-relative timings, not wall-clock-from-send, so queue position doesn't pollute the metric.

**3. Frontend — warn and/or serialize fairly.** When `panelCount > num_parallel`, show a banner ("Ollama runs N at a time; extra panels queued — timings include wait") and grey/annotate panels that were queued. Optionally offer a "fair mode" that launches at most `num_parallel` panels per wave so each panel gets a cold, uncontended runner and the batch/stream comparison is apples-to-apples.

**4. Docs.** State in README/CLAUDE.md that valid comparisons require `panelCount ≤ OLLAMA_NUM_PARALLEL`, and how to raise the Ollama cap.

### Acceptance Criteria

1. `/health` (or `/stats`) reports the effective `OLLAMA_NUM_PARALLEL`.
2. With 8 panels and a parallel cap of 2, each response carries separate `queue_wait` and generation-relative TTFT; the displayed comparison uses the generation-relative metric, and queued panels are visibly annotated.
3. A banner appears whenever `panelCount` exceeds the detected parallel cap.
4. With `panelCount ≤ num_parallel`, behavior and timings match today (no spurious queue wait).
5. A test asserts that, given a stubbed Ollama that serializes beyond 2 concurrent calls, the reported per-panel generation TTFT excludes queue wait.
