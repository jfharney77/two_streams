# Critique & Spec 4

## Criticism

**Per-panel prompt prefixes are not stored in conversation history, so they silently disappear from context on every turn after the first — making the feature appear to work while producing incoherent multi-turn conversations.**

The prefix feature (added in commit `deb4671`) lets each panel prepend an instruction to the shared user message before sending it to Ollama. In `handleSubmit`, the effective message is constructed per-panel:

```js
// App.jsx:273
const effectiveMsg = panelPrefixes[i] ? `${panelPrefixes[i]}\n\n${msg}` : msg
```

But the user message persisted into panel state is always the bare shared message:

```js
// App.jsx:229
const userMsg = { role: 'user', text: msg }   // prefix absent
// App.jsx:258
messages: [...msgs, userMsg]                  // stored without prefix
```

When the history is reconstructed for turn 2 (lines 235–248), it reads directly from `p.messages`, so the prior user turn appears in Ollama's context as the unprefixed text. Ollama therefore receives:

- **Turn 1 (sent):** `"Respond only in haiku form\n\nWhat is 2+2?"`
- **Turn 2 history:** `[{role:'user', content:'What is 2+2?'}, {role:'assistant', content:'…haiku…'}]`
- **Turn 2 current:** `"Respond only in haiku form\n\nWhat is recursion?"`

The model now has a conversation history that contradicts itself: it apparently answered a plain question in haiku, yet the prefix instruction only appeared in turn 1 and turn 2 individually, never as part of any coherent prior exchange. For an instruction like "Answer as a pirate" or "Be concise", the model simply drifts back toward default behaviour between turns as the injected instruction disappears from the accumulated context.

The feature's UI gives no indication of this limitation — the prefix textarea persists visually across turns, implying it is always active. Users who set a prefix expecting it to condition a multi-turn conversation will see it work on turn 1 and quietly fail on all subsequent turns.

**Evidence in code:**

| Location | What it shows |
|---|---|
| `App.jsx:229` | `userMsg` constructed from bare `msg` — no prefix |
| `App.jsx:258` | Panel state updated with `userMsg` — prefix not stored |
| `App.jsx:235–248` | History rebuilt from `p.messages`, which contains only bare `msg` entries |
| `App.jsx:273` | `effectiveMsg` includes prefix, but it is used only for the current turn's fetch body |
| `App.jsx:276–279` | The fetch payload includes `effectiveMsg` — but `panelHistories[i]` (built on line 235) has already been snapshotted without it |

**Why this is distinct from existing critiques:**
- CRITIQUE_SPEC: about TTFT *labelling* (what timing numbers mean)
- CRITIQUE_SPEC_2: about React *render frequency* (client-side performance)
- CRITIQUE_SPEC_3: about *server-side resource lifecycle* (orphaned Ollama generation)
- This critique: about *conversation state correctness* — a functional bug where a visible UI feature silently degrades after turn 1

---

## Spec

### Goal

Make per-panel prefixes behave consistently across all turns: the instruction in the prefix textarea should affect every turn of that panel's conversation, not just the current one.

### Approach

**Option A (minimal, store effective message): Store `effectiveMsg` in panel history instead of bare `msg`.**

Replace `userMsg` with a per-panel array of effective messages. The history passed to the backend already carries the correct content: Ollama's context stays consistent between turns because what was historically sent matches what is replayed.

**Option B (system prompt): Convert the prefix into a `system`-role message prepended to every request.**

This is semantically more correct — a per-panel "style" instruction belongs in the `system` role, not embedded in the `user` turn. The backend already passes a `messages` array to Ollama's `/api/chat`; prepending `{role: 'system', content: prefix}` gives the model a proper persistent instruction that is not confused with user dialogue.

Option B is the recommended approach: it matches how chat APIs intend per-session instructions to be expressed, it is cleanly separated from the conversation history, and it works without changing how history is stored.

### Specific changes (Option B)

| File | Change |
|---|---|
| `frontend/src/App.jsx` | Keep `userMsg = { role: 'user', text: msg }` (bare) — history storage is correct for display |
| `frontend/src/App.jsx` | In the fetch loop (lines 268–281), build the request body as: `{ message: msg, prefix: panelPrefixes[i], history: panelHistories[i], model: ... }` — pass prefix separately, not merged into message |
| `backend/main.py` | Add `prefix: str \| None = None` field to `ChatRequest` |
| `backend/main.py` | In both `chat_batch` and `chat_stream`: when `req.prefix` is non-empty, prepend `{"role": "system", "content": req.prefix}` to the `messages` list before sending to Ollama |
| `frontend/src/App.jsx` | Remove the `effectiveMsg` construction (line 273) — plain `msg` is passed as `message`, prefix travels as its own field |

### Acceptance criteria

1. With a prefix of "Respond only in haiku form" set on a panel, every assistant reply across three consecutive turns is a haiku — not just the first.
2. Panels without a prefix behave identically to the current implementation.
3. The stored panel history (shown in the chat bubble UI) continues to show the bare shared user message, not the prefix — the prefix is a per-panel configuration, not a user utterance.
4. Changing or clearing a prefix mid-conversation takes effect on the next submitted turn without corrupting prior history.
5. The backend's `messages` array sent to Ollama contains `{role: 'system', ...}` as the first element if and only if a non-empty prefix is provided; no system message is injected when prefix is empty/absent.
