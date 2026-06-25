# Spec 08: Runtime Model Selection

## Problem

The Ollama model is fixed at server startup via `OLLAMA_MODEL` in `backend/.env` (main.py:15).
Switching models requires stopping the server, editing the file, and restarting. For a tool
whose stated purpose is benchmarking LLM response behavior, this makes comparing models
across batch and stream modes impractical.

## Goal

The user can switch models from the UI without restarting the server.

## Approach

Add a `/models` endpoint that proxies Ollama's `/api/tags` to return the list of locally available
models. The frontend fetches this list on load and renders a model selector in the header. The
selected model is sent with each chat request.

## Backend Changes (`backend/main.py`)

**New endpoint**:

```python
@app.get("/models")
async def list_models():
    url = f"{OLLAMA_BASE_URL}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()
            return {"models": [m["name"] for m in data.get("models", [])]}
    except Exception as e:
        return {"models": [], "error": str(e)}
```

**Extend `ChatRequest`**:

```python
class ChatRequest(BaseModel):
    message: str
    model: str | None = None  # overrides OLLAMA_MODEL if provided
```

In both `/chat/batch` and `/chat/stream`, resolve the model:

```python
model = req.model or OLLAMA_MODEL
payload = {"model": model, "prompt": req.message, "stream": False}
```

**Update Vite proxy** (`frontend/vite.config.js`) to forward `/models`:

```js
proxy: {
  '/chat': 'http://localhost:8001',
  '/health': 'http://localhost:8001',
  '/stats': 'http://localhost:8001',
  '/models': 'http://localhost:8001',
},
```

## Frontend Changes (`frontend/src/App.jsx`)

**State**:

```js
const [availableModels, setAvailableModels] = useState([])
const [selectedModel, setSelectedModel] = useState('')
```

**Fetch models on mount**:

```js
useEffect(() => {
  fetch('/models')
    .then((r) => r.json())
    .then((data) => {
      setAvailableModels(data.models || [])
      if (data.models?.length > 0) setSelectedModel(data.models[0])
    })
    .catch(() => {})
}, [])
```

**Send model with each request** (in `handleSubmit`):

```js
body: JSON.stringify({ message: msg, model: selectedModel })
```

**Add model selector to header**:

```jsx
{availableModels.length > 1 && (
  <select
    value={selectedModel}
    onChange={(e) => setSelectedModel(e.target.value)}
    disabled={anyLoading}
    className="rounded-lg bg-gray-800 border border-gray-700 px-2 py-1 text-xs text-gray-200 outline-none focus:ring-1 focus:ring-indigo-500 transition"
  >
    {availableModels.map((m) => (
      <option key={m} value={m}>{m}</option>
    ))}
  </select>
)}
```

If only one model is available, show it as static text (no selector needed).

## Acceptance Criteria

- On load, the frontend fetches and displays all locally available Ollama models.
- Selecting a different model takes effect on the next send (no server restart required).
- If `/models` fails or returns an empty list, the UI falls back to the server-default model
  silently (sends `model: ""` which the backend resolves to `OLLAMA_MODEL`).
- The model selector is disabled while any panel is loading.
- Changing model does not clear panel history.
