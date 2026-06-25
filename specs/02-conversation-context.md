# Spec 02: True Multi-Turn Conversation Context

## Problem

The UI accumulates user and assistant messages visually across multiple sends, creating the
appearance of a chat. But the backend passes only `req.message` to Ollama with no prior turns.
The model cannot reference anything said before. The interface implies multi-turn; the behavior
is single-turn.

## Goal

The model receives the full conversation history on every turn so it can refer to prior exchanges.

## Approach

Pass conversation history from the frontend to the backend with each request. The backend formats
it as a single concatenated prompt before sending to Ollama. This avoids introducing a server-side
session store and keeps the backend stateless.

## Data Model

Extend `ChatRequest` to include history:

```python
class Message(BaseModel):
    role: str   # "user" or "assistant"
    text: str

class ChatRequest(BaseModel):
    message: str
    history: list[Message] = []
```

## Prompt Assembly (backend)

Add a helper used by both endpoints:

```python
def build_prompt(history: list[Message], message: str) -> str:
    parts = []
    for m in history:
        prefix = "User" if m.role == "user" else "Assistant"
        parts.append(f"{prefix}: {m.text}")
    parts.append(f"User: {message}")
    parts.append("Assistant:")
    return "\n".join(parts)
```

Both `/chat/batch` and `/chat/stream` replace `"prompt": req.message` with
`"prompt": build_prompt(req.history, req.message)`.

## Frontend Changes (`frontend/src/App.jsx`)

When building the fetch body, include the current panel's message history (excluding the user
message just added, since it's passed in `message`):

```js
const buildHistory = (panelMessages) =>
  panelMessages
    .filter((m) => m.role === 'user' || m.role === 'assistant')
    .map((m) => ({ role: m.role, text: m.text }))

// In handleSubmit, when constructing the fetch body:
body: JSON.stringify({ message: msg, history: buildHistory(panels[i].messages) })
```

Each panel maintains its own independent history, so batch and streaming panels diverge naturally
if their responses differ.

## Acceptance Criteria

- Sending "What is the capital of France?" followed by "What is its population?" returns a response
  about Paris's population, not a confused/generic answer.
- Each panel independently tracks its own history; panels do not share context.
- History is not sent on the first message (empty array).
- Adding history does not break TTFT/TTLT measurement in either endpoint.
