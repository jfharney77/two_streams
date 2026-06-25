# Critique & Spec

## Criticism

**The TTFT metric shown for batch panels is a server-internal artifact that the client never experienced, making the core comparison misleading.**

The `/chat/batch` endpoint (main.py:102) uses `stream: True` internally against Ollama so it can record the timestamp of the first generated token. It then buffers all tokens and returns a single JSON blob. The frontend displays this server-side "first token time" as the panel's TTFT.

However, the client received *zero* content until the entire response arrived. From the user's perspective, the batch panel's true time-to-first-token is identical to its TTLT — the full wait. Yet the UI renders a low TTFT (e.g. "450 ms") next to the batch panel alongside a much higher TTLT, implying batch nearly matches streaming for perceived responsiveness. It does not.

This directly contradicts the demo's stated purpose: "visually compare time-to-first-token (TTFT) / time-to-last-token (TTLT)" between batch and streaming. The comparison is only meaningful for streaming panels, where TTFT genuinely represents when the user first saw output. For batch panels, it is a misleading internal diagnostic, not a UX metric.

**Evidence in code:**
- `main.py:102` — batch endpoint uses `stream: True` to Ollama
- `main.py:117–119` — `first_token_time` captured but never forwarded to the client as a stream
- `main.py:131–135` — response returned as one JSON; client receives it only after `t_end`
- `App.jsx:291–296` — frontend renders `data.time_to_first_token_ms` as TTFT, indistinguishable in the UI from the streaming panel's genuinely client-visible TTFT

---

## Spec

### Goal

Make the batch panel's timing display accurate: communicate that for a batch request, the client-visible TTFT equals the TTLT, while preserving the server-side first-token timestamp as a secondary "internal TTFT" for those who want to see it.

### Approach

**1. Rename / reframe what the batch endpoint returns.**

Rename `time_to_first_token_ms` in the batch response to `internal_ttft_ms` (the time Ollama generated its first token inside the server). Keep `time_to_last_token_ms` as-is. Add a new field `client_ttft_ms` that equals `time_to_last_token_ms` — because that is when the client actually received its first byte of content.

**2. Update the frontend TimingBar for batch panels.**

- Primary TTFT row: show `client_ttft_ms` labelled as **TTFT (client)** — this is what the user actually experienced.
- Secondary row (subdued): show `internal_ttft_ms` labelled as **TTFT (server)** — an informational metric showing how quickly the model started generating internally.
- The gap between the two visually illustrates the cost of batching: the model was generating for X ms before the client saw anything.

**3. No changes needed for stream panels** — their TTFT already reflects client-visible latency (the first SSE frame arrives as soon as the backend emits it).

### Specific changes

| File | Change |
|---|---|
| `backend/main.py` | In `chat_batch`: return `{"response": ..., "client_ttft_ms": ttlt, "internal_ttft_ms": ttft, "time_to_last_token_ms": ttlt}` |
| `frontend/src/App.jsx` | Batch `.then()` handler: map `client_ttft_ms` → `timing.ttft`, `internal_ttft_ms` → `timing.internalTtft` |
| `frontend/src/App.jsx` | `TimingBar` props: accept optional `internalTtft`; for batch panels render a second line in muted style |
| `frontend/src/App.jsx` | `ChatPanel` → `TimingBar`: pass `isBatch` and `internalTtft` through |

### Acceptance criteria

1. Batch panels display **TTFT (client): X ms** where X equals the TTLT value — confirming the user waited the full generation time before seeing anything.
2. Batch panels display a secondary **TTFT (server): Y ms** in muted styling, where Y < X, showing when the model internally generated its first token.
3. Stream panels are unchanged: single TTFT row, no secondary row.
4. A side-by-side run at 2 panels makes the batch vs stream difference unambiguous: stream TTFT is fast, batch client-TTFT is slow (matching its TTLT).
5. No regression in abort handling, history snapshotting, or VRAM polling.
