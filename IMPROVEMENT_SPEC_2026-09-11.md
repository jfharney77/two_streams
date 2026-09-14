# Improvement Spec — two_streams
**Date:** 2026-09-11

A side-by-side demo contrasting batch vs. streaming LLM responses from Ollama: N panels (2/4/6/8),
left half call `/chat/batch`, right half call `/chat/stream` (SSE), all fired simultaneously so
TTFT and TTLT are visually comparable, with VRAM polled from Ollama's `/api/ps`. Single-file
FastAPI backend, single-component React app, GitLab CI. Zero test files.

## 1. Make the measurements defensible

**Problem.** The app's entire output is timing numbers — TTFT and TTLT compared across panels —
and nothing establishes that they mean what they appear to mean. Eight panels firing at once
against one Ollama instance are competing for the same GPU, so the "comparison" is measuring queue
contention as much as batch-vs-stream. The batch panel's TTFT is also definitionally its TTLT,
which makes the left/right comparison easy to misread.

**Do.**
- Record timing on the backend at well-defined points (request received, first token from Ollama,
  last token) and send those to the client rather than measuring in the browser, where render and
  event-loop delays contaminate it.
- Show N and the concurrency explicitly in the results, and add a sequential mode (run panels one
  at a time) so contention can be separated from the streaming effect.
- Label the batch panel's single timing honestly rather than showing a TTFT that equals TTLT.

**Done when.** The UI states its methodology and a sequential run can be compared against a
concurrent one.

## 2. Add tests — there are none

**Problem.** Zero test files. The backend is small enough that this is a half-day of work, and the
SSE re-emission path (parsing Ollama's stream, computing rolling TTFT/TTLT, framing SSE) is exactly
the kind of code that breaks subtly when Ollama's response shape changes.

**Do.**
- Test against a fake Ollama: a fixture streaming response, asserting each SSE frame carries
  `token`, `done`, and monotonically increasing timings; and a batch response asserting the timing
  fields.
- Test the failure paths: Ollama unreachable, a truncated stream, a malformed JSON line mid-stream,
  and a model that doesn't exist — each must produce a clean SSE error frame, not a hang.
- Wire into the existing `.gitlab-ci.yml`.

**Done when.** `pytest` covers the streaming parser and every failure mode, and CI runs it.

## 3. Handle the client disconnect and cancel path

**Problem.** Eight concurrent generations against a local Ollama is a heavy load. If the user
navigates away, closes the tab, or clicks run again, the old generations keep going — Ollama has no
idea the client left, and the VRAM readout the app is showing gets worse for reasons the app caused.

**Do.**
- Detect client disconnect in the SSE endpoint and cancel the upstream Ollama request.
- Abort in-flight fetches on the client when a new run starts or the panel count changes.
- Add a Stop button that cancels every panel, and show cancelled state distinctly from completed.

**Done when.** Closing the tab mid-run leaves no generation running on the GPU.

## 4. Make the VRAM readout meaningful

**Problem.** `/stats` polls Ollama's `/api/ps` and sums `size_vram` across loaded models. That's
total resident model memory — it doesn't move meaningfully during inference, doesn't include KV
cache growth, and doesn't attribute anything to this app. A number labeled "VRAM usage" next to a
running inference implies a causal relationship that isn't there.

**Do.**
- Label it precisely — "Ollama resident model memory" — and state that it reflects loaded models,
  not inference activity.
- Add what actually varies: `nvidia-smi`-derived total GPU memory and utilization, sampled on the
  same clock, so the graph shows something that moves during a run.
- Show the model load event distinctly, since a cold load is the biggest timing outlier in any run.

**Done when.** Every number on screen is labeled with what it measures and where it came from.

## 5. Consolidate five critique specs and add a results artifact

**Problem.** The root holds `CRITIQUE_SPEC.md` through `_5`, `IMPROVEMENTS.md`,
`POWERPOINT_SPEC.md`, `two_streams.pptx`, `build_deck.py`, and `ideas.txt` — for a project whose
entire source is one `main.py` and one `App.jsx`. And a demo that produces interesting numbers
keeps none of them.

**Do.**
- Triage the five critique specs, `IMPROVEMENTS.md`, and `ideas.txt` into one `ROADMAP.md` +
  `CHANGELOG.md`; move deck files under `deck/`.
- Add an export: each run writes a JSON with the prompt, model, panel count, mode, and per-panel
  timings — so a comparison can be revisited, charted, or put in the deck.
- Put one reference run's numbers in the README with the hardware and model named.

**Done when.** The root is README, CLAUDE.md, ROADMAP, CHANGELOG, backend, frontend, scripts, deck
— and runs produce a saved artifact.
