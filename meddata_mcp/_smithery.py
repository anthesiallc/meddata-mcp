"""ASGI middleware for hosting on Smithery.

Smithery's gateway forwards each user's configuration on the request to /mcp,
either as a base64-encoded JSON `config` query parameter or as flat/dot-notation
query parameters. This middleware extracts the MedData API key from whichever
form is present and stashes it in a ContextVar for the duration of the request,
so each request uses its own caller's key (no shared global that could leak one
user's key into another's concurrent request).

Pair this with FastMCP(stateless_http=True) so the tool call is handled within
the same request context that sets the key.
"""

import base64
import json
from urllib.parse import parse_qs, unquote

from .config import request_api_key


def _extract_api_key(query_string: str) -> str | None:
    """Pull the MedData API key out of Smithery's request config."""
    qs = parse_qs(query_string)
    # 1) Base64-encoded JSON config blob: ?config=<base64>
    if "config" in qs and qs["config"]:
        try:
            decoded = base64.b64decode(unquote(qs["config"][0]))
            cfg = json.loads(decoded)
            if isinstance(cfg, dict):
                key = cfg.get("apiKey") or cfg.get("meddataApiKey")
                if key:
                    return key
        except Exception:
            pass
    # 2) Flat or dot-notation query params: ?apiKey=... or ?config.apiKey=...
    for name in ("apiKey", "meddataApiKey", "config.apiKey"):
        if name in qs and qs[name]:
            return qs[name][0]
    return None


class SmitheryConfigMiddleware:
    """Set the per-request API key ContextVar from the incoming /mcp request."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        token = None
        if scope.get("type") == "http" and scope.get("path") in ("/mcp", "/mcp/"):
            key = _extract_api_key(scope.get("query_string", b"").decode())
            if key:
                token = request_api_key.set(key)
        try:
            await self.app(scope, receive, send)
        finally:
            if token is not None:
                request_api_key.reset(token)
