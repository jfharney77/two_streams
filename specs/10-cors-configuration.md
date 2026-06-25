# Spec 10: Configurable CORS Origins

## Problem

`allow_origins=["*"]` is hardcoded in the FastAPI CORS middleware (main.py:20-25) with no
environment gating. This is acceptable for local development but becomes a security issue if the
backend is ever deployed to a server accessible from the internet — any website can make
cross-origin requests to it, including sending prompts and reading responses. Since the project
already uses `python-dotenv`, gating this on an environment variable is trivial.

Additionally, `allow_credentials=True` combined with `allow_origins=["*"]` is technically invalid
per the CORS spec (browsers reject credentialed wildcard responses). This combination currently
works only because the frontend doesn't send credentials, but it's a latent bug.

## Goal

CORS origins are configurable via `.env`. Wildcard is the local-dev default; deployments can
restrict to specific origins. The `credentials` setting is corrected.

## Backend Changes (`backend/main.py`)

Read allowed origins from the environment:

```python
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "*")

# Parse into a list; "*" stays as-is, otherwise split on comma
if CORS_ORIGINS == "*":
    cors_origins = ["*"]
    allow_credentials = False   # wildcard + credentials is invalid per spec
else:
    cors_origins = [o.strip() for o in CORS_ORIGINS.split(",") if o.strip()]
    allow_credentials = True

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

## `.env.example` Changes

Add the new variable with documentation:

```
# Comma-separated allowed origins, or * for any (local dev only)
# Example: CORS_ORIGINS=https://your-domain.com,https://other.example.com
CORS_ORIGINS=*
```

## Local Dev Impact

No change — `CORS_ORIGINS` defaults to `"*"` if not set, preserving current behavior exactly.

## Deployment Usage

For a deployed backend:

```
CORS_ORIGINS=https://your-frontend-domain.com
```

Requests from any other origin will be refused by the browser's CORS preflight.

## Acceptance Criteria

- With `CORS_ORIGINS` unset or `*`, the server behaves identically to today.
- With `CORS_ORIGINS=https://example.com`, only that origin is allowed; a request from a
  different origin is rejected with a CORS error.
- `allow_credentials` is `False` when using wildcard, `True` when specific origins are set.
- No hardcoded origin values remain in `main.py`.
- `.env.example` documents the new variable.
