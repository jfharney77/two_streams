# Spec 09: Per-Panel Prompt Overrides

## Problem

Every panel receives the exact same `message` string (App.jsx:164-175). This makes the tool
useful for timing comparisons only. There is no way to test how a prompt variation, a system
prompt prefix, or a different phrasing affects response quality or speed across batch vs. stream
modes simultaneously. The symmetry is enforced by the architecture, not the use case.

## Goal

Optionally attach a per-panel prefix (system prompt or prompt modifier) that is prepended to the
shared message before it is sent to the backend. The shared input remains the primary entry point;
per-panel overrides are additive and optional.

## Approach

Add an expandable "override" field to each panel header. When non-empty, it is prepended to the
shared message separated by a newline. The backend needs no changes — the assembled prompt arrives
as `message`.

## Data Model Change

Extend panel state to include a `promptPrefix` string:

```js
function initPanels(count) {
  return Array.from({ length: count }, () => ({
    messages: [],
    timing: { ttft: null, ttlt: null },
    loading: false,
    promptPrefix: '',
  }))
}
```

Add a setter in `handleCountChange` to preserve prefixes when count increases (pad with empty
string objects), but reset when count decreases (existing behavior is fine here — user has chosen
a layout change).

## Frontend Changes (`frontend/src/App.jsx`)

**Panel prefix state update helper**:

```js
const updatePanelPrefix = useCallback((idx, value) => {
  setPanels((prev) => {
    const next = [...prev]
    next[idx] = { ...next[idx], promptPrefix: value }
    return next
  })
}, [])
```

**Prompt assembly in `handleSubmit`**:

```js
const assemblePrompt = (panelIdx, baseMsg) => {
  const prefix = panels[panelIdx].promptPrefix.trim()
  return prefix ? `${prefix}\n\n${baseMsg}` : baseMsg
}

// In the fetch loop:
body: JSON.stringify({ message: assemblePrompt(i, msg) })
```

**`ChatPanel` changes**:

Pass `promptPrefix` and `onPrefixChange` as props. Add a collapsible prefix input in the panel
header (collapsed by default, toggled by a small "⚙" icon):

```jsx
function ChatPanel({ title, messages, timing, loading, isBatch, promptPrefix, onPrefixChange }) {
  const [showPrefix, setShowPrefix] = useState(false)

  return (
    <div className="flex flex-col ...">
      <div className="panel-header ... flex items-center gap-1.5">
        <span ...>●</span>
        <span className="truncate flex-1">{title}</span>
        <button
          onClick={() => setShowPrefix((v) => !v)}
          className="text-gray-500 hover:text-gray-300 text-[10px] px-1"
          title="Panel prompt prefix"
        >⚙</button>
        {loading && <span className="...animate-pulse" />}
      </div>
      {showPrefix && (
        <div className="px-2 py-1 border-b border-gray-700 bg-gray-800/50">
          <textarea
            value={promptPrefix}
            onChange={(e) => onPrefixChange(e.target.value)}
            placeholder="System / prefix prompt (prepended to each message)…"
            rows={2}
            disabled={loading}
            className="w-full bg-transparent text-[10px] text-gray-300 placeholder-gray-600 resize-none outline-none"
          />
        </div>
      )}
      {/* rest of panel */}
    </div>
  )
}
```

Pass `promptPrefix={p.promptPrefix}` and `onPrefixChange={(v) => updatePanelPrefix(i, v)}` in
both the batch and stream panel render loops.

## Acceptance Criteria

- By default, no prefix is set and behavior is identical to the current implementation.
- A non-empty prefix is prepended to the shared prompt before sending; the assembled string is
  what appears in the request body.
- The prefix input is per-panel; batch and stream panels can have independent prefixes.
- The prefix persists across multiple sends within the same session until the panel is reset
  (panel count change) or the user clears it.
- The prefix is not shown in the chat message history (only the user's shared prompt is shown).
- Prefixes are preserved when switching between sends.
