"""Shared configuration and per-request key resolution.

The API key can arrive two ways:
- MEDDATA_API_KEY env var (stdio / local use, and a single-tenant default), or
- per request via Smithery's config (set into request_api_key by the HTTP
  middleware in _smithery.py).

resolve_api_key() prefers the per-request value and falls back to the env var.
"""

import contextvars
import os

BASE_URL = os.environ.get("MEDDATA_BASE_URL", "https://meddata.anthesia.io").rstrip("/")
API_KEY = os.environ.get("MEDDATA_API_KEY", "")
TIMEOUT = float(os.environ.get("MEDDATA_TIMEOUT", "30"))

# Set per request by the Smithery middleware; unset in stdio mode.
request_api_key: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "meddata_api_key", default=None
)


def resolve_api_key() -> str:
    """Return the caller's API key: per-request value if set, else the env var."""
    return request_api_key.get() or API_KEY
