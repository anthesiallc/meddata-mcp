"""Tools, onboarding copy and listing files.

Run with:  pip install -e . pytest  &&  python -m pytest

Every tool is still offered and still calls the same endpoint with the
caller's key. What changed is the guidance: registrations are closed, so no
file offers a free key, and interaction results are described as developer
reference data that do not establish the absence of an interaction. Nothing
here makes a network call; requests go to an in-process transport.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import httpx
import pytest

from meddata_mcp import config, server

ROOT = Path(__file__).resolve().parents[1]
NOTICE = (
    "New registrations are closed. Public API access ends January 15, 2027, "
    "at noon Eastern time. Questions? Contact support@anthesia.io."
)
EMPTY = "does not establish that no interaction exists"
KEY = "md_" + "0" * 64
TOOLS = {
    "search_drugs", "get_drug", "get_drug_by_ndc", "search_supplements",
    "get_supplement", "check_interactions", "assess_routine", "get_usage",
}


def _tools() -> dict:
    return {tool.name: tool for tool in asyncio.run(server.mcp.list_tools())}


def test_every_tool_is_still_offered_with_a_valid_definition():
    tools = _tools()

    assert set(tools) == TOOLS
    for tool in tools.values():
        assert tool.description and tool.inputSchema["type"] == "object"


def test_the_instructions_describe_reference_data_not_screening():
    text = server.mcp.instructions

    assert "screen" not in text.lower()
    assert "should not be relied upon for medical decisions" in text
    assert "An empty interaction result " + EMPTY in text
    assert text.endswith(NOTICE)


def test_check_interactions_states_its_limits():
    description = " ".join(_tools()["check_interactions"].description.split())

    assert "not a safety screen" in description
    assert EMPTY in description and "medical decisions" in description
    assert "proven safe" not in description


def test_a_missing_key_explains_the_closure_and_calls_nothing(monkeypatch):
    monkeypatch.setattr(server, "resolve_api_key", lambda: "")

    def no_client(*args, **kwargs):
        raise AssertionError("no request is made without a key")

    monkeypatch.setattr(server.httpx, "AsyncClient", no_client)

    for call in (server.get_usage(), server.check_interactions(["a", "b"]), server.assess_routine(["a", "b"])):
        result = asyncio.run(call)
        assert result["error"] == "missing_api_key"
        assert result["detail"].endswith(NOTICE)


@pytest.fixture
def api(monkeypatch) -> list[httpx.Request]:
    """The caller's existing key, and a recorded API that answers 200."""
    seen: list[httpx.Request] = []
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"plan": "starter", "current_usage": 3})

    monkeypatch.setattr(
        server.httpx, "AsyncClient",
        lambda *a, **k: real(*a, transport=httpx.MockTransport(handler), **k),
    )
    monkeypatch.setattr(server, "resolve_api_key", lambda: KEY)
    return seen


def test_an_existing_key_still_reaches_the_api(api):
    assert asyncio.run(server.get_usage()) == {"plan": "starter", "current_usage": 3}

    (request,) = api
    assert request.url.path == "/api/v1/billing/usage"
    assert request.headers["X-API-Key"] == KEY


def test_check_interactions_still_calls_the_same_endpoint(api):
    asyncio.run(server.check_interactions(["warfarin", "aspirin"]))

    (request,) = api
    assert request.url.path == "/api/v1/interactions/check"
    assert request.url.params["items"] == "warfarin,aspirin"


def test_a_hosted_callers_key_still_wins_over_the_environment(monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "md_env")
    token = config.request_api_key.set("md_session")
    try:
        assert config.resolve_api_key() == "md_session"
    finally:
        config.request_api_key.reset(token)
    assert config.resolve_api_key() == "md_env"


def test_no_file_offers_a_new_key():
    for name in ("README.md", "smithery.yaml", "server.json", "pyproject.toml", "meddata_mcp/server.py"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "Get a free one" not in text and "no card" not in text, name
        assert "/api/v1/signup" not in text, name


def test_the_listing_files_carry_the_notice():
    listing = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    (variable,) = listing["packages"][0]["environmentVariables"]
    smithery = " ".join((ROOT / "smithery.yaml").read_text(encoding="utf-8").split())

    assert "New registrations are closed" in variable["description"]
    assert "New registrations are closed" in smithery
    assert NOTICE in (ROOT / "README.md").read_text(encoding="utf-8")


def test_the_mcp_dependency_stays_below_2():
    """mcp 2.x removed mcp.server.fastmcp, which server.py imports."""
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert re.search(r'"mcp>=[0-9.]+,<2"', pyproject)
