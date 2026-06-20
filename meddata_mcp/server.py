"""MedData MCP server.

Exposes the MedData REST API (https://meddata.anthesia.io) as Model Context
Protocol tools so that agents and MCP-capable clients (Claude Desktop, Cursor,
ChatGPT connectors, agent frameworks) can look up drug and supplement data and
check interactions conversationally.

This is a thin wrapper: every tool maps to one REST endpoint. The API key is
read from the MEDDATA_API_KEY environment variable. Get a free key (250
calls/month, no card) from https://meddata.anthesia.io or by POSTing your email
to /api/v1/signup -- the key comes back in the response.

Run it:
    MEDDATA_API_KEY=md_... meddata-mcp                 # stdio (default)
    MEDDATA_API_KEY=md_... meddata-mcp --http          # streamable-http
    MEDDATA_API_KEY=md_... python -m meddata_mcp.server # equivalent

Drug and supplement data is for informational purposes only and is not medical
advice. Interaction data comes from established medical databases; it is never
generated or inferred.
"""

import os
import sys
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

BASE_URL = os.environ.get("MEDDATA_BASE_URL", "https://meddata.anthesia.io").rstrip("/")
API_KEY = os.environ.get("MEDDATA_API_KEY", "")
TIMEOUT = float(os.environ.get("MEDDATA_TIMEOUT", "30"))

mcp = FastMCP(
    "meddata",
    instructions=(
        "Tools for looking up drug and supplement information and checking "
        "interactions, backed by free U.S. government health databases (openFDA, "
        "RxNorm, DailyMed, FDA Orange Book, NADAC, NIH ODS). Use search_drugs / "
        "search_supplements to find an item, then get_drug / get_supplement for "
        "the full profile, and check_interactions to screen a list of drugs and "
        "supplements together. Results are informational only, not medical advice."
    ),
)


async def _get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call a MedData GET endpoint and return parsed JSON (or an error dict)."""
    if not API_KEY:
        return {
            "error": "missing_api_key",
            "detail": (
                "Set the MEDDATA_API_KEY environment variable. Get a free key at "
                "https://meddata.anthesia.io (no credit card)."
            ),
        }
    headers = {"X-API-Key": API_KEY, "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.get(f"{BASE_URL}{path}", params=params, headers=headers)
    except httpx.RequestError as exc:
        return {"error": "network_error", "detail": str(exc)}

    if resp.status_code >= 400:
        # The API returns a structured ErrorResponse; pass its detail through.
        try:
            body = resp.json()
        except ValueError:
            body = {"detail": resp.text[:500]}
        return {
            "error": f"http_{resp.status_code}",
            "detail": body.get("detail") or body.get("error") or "Request failed.",
            "status_code": resp.status_code,
        }
    try:
        return resp.json()
    except ValueError:
        return {"error": "bad_response", "detail": "API returned non-JSON content."}


def _join(items: list[str]) -> str:
    """Join a list of names into the comma-separated form the API expects."""
    return ",".join(i.strip() for i in items if i and i.strip())


@mcp.tool()
async def search_drugs(name: str, limit: int = 10) -> dict[str, Any]:
    """Search for drugs by brand or generic name.

    Returns matching drugs with their RxCUI (the identifier you pass to
    get_drug), generic and brand names, and dosage form/strength when known.
    Use this first when you have a drug name but need its details or RxCUI.

    Args:
        name: Brand or generic drug name, e.g. "aspirin" or "Lipitor".
        limit: Max results to return (1-50).
    """
    return await _get("/api/v1/drugs/search", {"name": name, "limit": limit})


@mcp.tool()
async def get_drug(rxcui: str) -> dict[str, Any]:
    """Get the full profile for a drug by its RxCUI.

    Returns names, dosage forms, NDC codes, label sections, and related data.
    Get the RxCUI from search_drugs first if you only have a name.

    Args:
        rxcui: RxNorm Concept Unique Identifier, e.g. "1191" for aspirin.
    """
    return await _get(f"/api/v1/drugs/{rxcui}")


@mcp.tool()
async def get_drug_by_ndc(ndc_code: str) -> dict[str, Any]:
    """Get a drug profile by its NDC (National Drug Code) package code.

    Use when you have an NDC from a label or packaging rather than a name.

    Args:
        ndc_code: NDC code, e.g. "0363-0160".
    """
    return await _get(f"/api/v1/drugs/ndc/{ndc_code}")


@mcp.tool()
async def search_supplements(name: str, limit: int = 10) -> dict[str, Any]:
    """Search for dietary supplements by name.

    Returns matching supplements with their IDs (pass to get_supplement) and
    summary info. Use first when you have a supplement name like "Vitamin D"
    or "Fish Oil".

    Args:
        name: Supplement name, e.g. "Vitamin D" or "magnesium".
        limit: Max results to return (1-50).
    """
    return await _get("/api/v1/supplements/search", {"name": name, "limit": limit})


@mcp.tool()
async def get_supplement(supplement_id: int) -> dict[str, Any]:
    """Get the full fact sheet for a supplement by its ID.

    Returns ingredients, recommended intake, and NIH reference data. Get the ID
    from search_supplements first.

    Args:
        supplement_id: Numeric supplement ID from search_supplements.
    """
    return await _get(f"/api/v1/supplements/{supplement_id}")


@mcp.tool()
async def check_interactions(items: list[str]) -> dict[str, Any]:
    """Check interactions across a mixed list of drugs and supplements.

    Accepts 2-10 items (drug names, supplement names, or both) and returns known
    interactions among them. Interaction data comes from established medical
    databases; it is never generated or inferred, so an empty result means none
    were found in those sources, not that the combination is proven safe.

    Args:
        items: 2-10 drug and/or supplement names,
            e.g. ["warfarin", "aspirin", "Fish Oil"].
    """
    if len(items) < 2:
        return {"error": "too_few_items", "detail": "Provide at least 2 items to compare."}
    if len(items) > 10:
        return {"error": "too_many_items", "detail": "Provide at most 10 items."}
    return await _get("/api/v1/interactions/check", {"items": _join(items)})


@mcp.tool()
async def get_usage() -> dict[str, Any]:
    """Show this API key's current billing period usage and plan limits."""
    return await _get("/api/v1/billing/usage")


def main() -> None:
    """Run the MCP server. Use --http for streamable-HTTP, otherwise stdio."""
    transport = "streamable-http" if "--http" in sys.argv else "stdio"
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
