# Roadmap

Triage of the five review specs, `IMPROVEMENTS.md`, and `ideas.txt` (all now in `docs/archive/`).
Finished work is listed in `CHANGELOG.md`.

## Triage result

| Source | Status |
|---|---|
| `specs/01`–`10` / `ideas.txt` | Done. 02 shipped as `/api/chat` messages rather than a flat prompt; 09 as a system message (CRITIQUE_SPEC_4). |
| CRITIQUE_SPEC (batch TTFT labelling) | Done, then superseded: batch now shows one "Full response" number. |
| CRITIQUE_SPEC_2 (render frequency) | Done. |
| CRITIQUE_SPEC_3 (orphaned generations) | Done. Now covered by real-socket tests. |
| CRITIQUE_SPEC_4 (prefix drops out of context) | Done. |
| CRITIQUE_SPEC_5 (Ollama parallelism cap) | **Partly done.** Sequential mode and `inflight_at_start` show when requests contend. Still open: see below. |
| `IMPROVEMENTS.md` | Moved into `CHANGELOG.md`. |

## Open

### Measurement
- **Detect `OLLAMA_NUM_PARALLEL`** (CRITIQUE_SPEC_5). Ollama does not expose this over its API,
  so it would have to come from configuration. Warn when N exceeds it.
- **Report queue wait separately from generation** (CRITIQUE_SPEC_5). The summary already has
  Ollama's `load_ms` and `prompt_eval_ms`, so `server_ttft_ms - load_ms - prompt_eval_ms`
  estimates time spent waiting in the queue. Validate that estimate against a stub that
  serializes past two concurrent calls, then display it.
- **Wave mode** (CRITIQUE_SPEC_5): run at most `num_parallel` panels at a time. This sits between
  sequential and concurrent.
- Mark each panel's first and last token on the telemetry charts. Both use the backend clock
  (`received_at_ms`), so they can share an axis.

### Quality
- Frontend has no tests or linter. Candidates: Vitest for `summarizeRun`/`toSample` and the SSE
  line parser (extract it from `handleSubmit` first), ESLint with the react-hooks plugin.
- `App.jsx` is ~1,000 lines in one file. Split out `Telemetry`, `RunComparison`, and the panel
  runner once there are tests to catch regressions.

### Deck and docs
- Rebuild `deck/two_streams.pptx`. Slide 7 shows illustrative timings, and slides 6 and 8 describe
  the pre-2026-09 app. `deck/build_deck.py` has the text fixes; replace the demo numbers with
  `deck/reference_runs/` and regenerate (see `DEFERRED_ACTIONS.md`).
- `docs/GITHUB_DEPLOYMENT.md` describes GitHub Pages and GHCR, but CI is GitLab → Railway. Decide
  which deployment path is real.
- `frontend/dist/` is committed but stale. CI builds it fresh and the Railway job deletes it.
  Stop tracking it (see `DEFERRED_ACTIONS.md`).
