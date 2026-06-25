# Spec 06: Aborted Stream Visual Indicator

## Problem

When the user submits a new prompt while panels are still loading, `abortRef.current.abort()` is
called (App.jsx:147). The `AbortError` is silently swallowed in the streaming panel's `catch`
block (App.jsx:242-244). The `finally` block sets `loading: false`, but the partial assistant
message already appended to the panel stays there verbatim with no indication that it was cut off.

A user reading the conversation log cannot distinguish a complete response from a truncated one.
If conversation history is later sent to the backend (Spec 02), a silently truncated message will
corrupt context.

## Goal

Aborted assistant messages are visually marked as truncated and flagged in the message data so
downstream consumers (e.g., history assembly) can handle them correctly.

## Data Model Change

Extend the message shape to include an optional `truncated` flag:

```js
// message: { role, text, truncated?: boolean }
```

## Frontend Changes (`frontend/src/App.jsx`)

**In the streaming panel's `catch` block**, distinguish `AbortError` from real errors:

```js
} catch (err) {
  if (err.name === 'AbortError') {
    // Mark the last assistant message as truncated
    updatePanel(i, (p) => {
      const msgs = [...p.messages]
      if (msgs.length > 0 && msgs[msgs.length - 1].role === 'assistant') {
        msgs[msgs.length - 1] = { ...msgs[msgs.length - 1], truncated: true }
      }
      return { messages: msgs }
    })
  } else {
    updatePanel(i, (p) => ({
      messages: [...p.messages, { role: 'assistant', text: `Error: ${err.message}` }],
    }))
  }
}
```

**In `ChatMessage`**, render a truncation indicator when `truncated` is true:

```jsx
function ChatMessage({ role, text, truncated }) {
  return (
    <div className={`flex ${role === 'user' ? 'justify-end' : 'justify-start'} mb-2`}>
      <div className={`max-w-[90%] rounded-2xl px-3 py-2 text-xs leading-relaxed whitespace-pre-wrap ${
        role === 'user'
          ? 'bg-indigo-600 text-white rounded-br-md'
          : 'bg-gray-800 text-gray-100 rounded-bl-md'
      } ${truncated ? 'opacity-50' : ''}`}>
        {text}
        {truncated && (
          <span className="block mt-1 text-[9px] text-yellow-500 font-mono">[interrupted]</span>
        )}
      </div>
    </div>
  )
}
```

Pass `truncated={m.truncated}` in the `ChatMessage` render call.

**In history assembly (Spec 02)**, skip truncated messages:

```js
const buildHistory = (panelMessages) =>
  panelMessages
    .filter((m) => !m.truncated && (m.role === 'user' || m.role === 'assistant'))
    .map((m) => ({ role: m.role, text: m.text }))
```

## Acceptance Criteria

- Interrupting a mid-stream response dims the partial message and appends `[interrupted]`.
- Batch panels are unaffected (they are either fully loaded or fully cancelled with no partial).
- A non-abort error still shows `Error: {message}` as before.
- Truncated messages are visually distinguishable at a glance without hovering.
