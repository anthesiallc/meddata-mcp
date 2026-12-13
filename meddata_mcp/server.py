"""MedData MCP server.

Exposes the MedData REST API (https://meddata.anthesia.io) as Model Context
Protocol tools so that agents and MCP-capable clients (Claude Desktop, Cursor,
ChatGPT connectors, agent frameworks) can look up drug and supplement data and
check interactions conversationally.

This is a thin wrapper: every tool maps to one REST endpoint.

The API key is resolved per request: in stdio/local mode from the
MEDDATA_API_KEY environment variable; when hosted over HTTP (e.g. on Smithery)
from each caller's session config. New registrations are closed: public API
access ends January 15, 2027, at noon Eastern time, and an existing key keeps
working until then. Questions: support@anthesia.io.

Run it:
    MEDDATA_API_KEY=md_... meddata-mcp                 # stdio (default)
    MEDDATA_API_KEY=md_... meddata-mcp --http          # streamable-HTTP on $PORT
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
from mcp.server.transport_security import TransportSecuritySettings

from .config import BASE_URL, TIMEOUT, resolve_api_key

# Shown wherever a caller could otherwise look for a way to get a key.
CLOSURE_NOTICE = (
    "New registrations are closed. Public API access ends January 15, 2027, "
    "at noon Eastern time. Questions? Contact support@anthesia.io."
)

# stateless_http=True so that, when hosted over HTTP, each tool call is handled
# within the request that carried the caller's config (see _smithery.py).
#
# DNS-rebinding protection validates the Host header against an allowlist, which
# is meant for servers bound to localhost. This is a public, multi-tenant HTTP
# gateway reached through Railway/Smithery under arbitrary hostnames, so that
# check is disabled here; access is gated by the per-request MedData API key and
# the API's own quotas, not by the Host header.
mcp = FastMCP(
    name="MedData",
    stateless_http=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    instructions=(
        "Tools for looking up drug and supplement reference data, backed by free "
        "U.S. government health databases (openFDA, RxNorm, DailyMed, FDA Orange "
        "Book, NADAC, NIH ODS). Use search_drugs / search_supplements to find an "
        "item, then get_drug / get_supplement for the full profile. Results are "
        "developer reference data for informational purposes only, not medical "
        "advice, and should not be relied upon for medical decisions. An empty "
        "interaction result does not establish that no interaction exists. "
        + CLOSURE_NOTICE
    ),
)


async def _get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call a MedData GET endpoint and return parsed JSON (or an error dict)."""
    api_key = resolve_api_key()
    if not api_key:
        return {
            "error": "missing_api_key",
            "detail": (
                "No MedData API key configured. Set the MEDDATA_API_KEY environment "
                "variable (stdio) or provide your key in the client config (hosted). "
                + CLOSURE_NOTICE
            ),
        }
    headers = {"X-API-Key": api_key, "Accept": "application/json"}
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


async def _post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """Call a MedData POST endpoint and return parsed JSON (or an error dict)."""
    api_key = resolve_api_key()
    if not api_key:
        return {
            "error": "missing_api_key",
            "detail": (
                "No MedData API key configured. Set the MEDDATA_API_KEY environment "
                "variable (stdio) or provide your key in the client config (hosted). "
                + CLOSURE_NOTICE
            ),
        }
    headers = {"X-API-Key": api_key, "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.post(f"{BASE_URL}{path}", json=body, headers=headers)
    except httpx.RequestError as exc:
        return {"error": "network_error", "detail": str(exc)}

    if resp.status_code >= 400:
        try:
            payload = resp.json()
        except ValueError:
            payload = {"detail": resp.text[:500]}
        return {
            "error": f"http_{resp.status_code}",
            "detail": payload.get("detail") or payload.get("error") or "Request failed.",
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
    """List interaction records found for a mixed list of drugs and supplements.

    Accepts 2-10 items (drug names, supplement names, or both) and returns the
    interaction records found among them in established medical databases;
    nothing is generated or inferred. This is developer reference data, not a
    safety screen: an empty result does not establish that no interaction
    exists, and the result should not be relied upon for medical decisions.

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
async def assess_routine(
    items: list[str],
    goals: list[str] | None = None,
    with_food: bool | None = None,
    medication_timing: str | None = None,
    class_matching: bool = False,
) -> dict[str, Any]:
    """Assess a whole routine of drugs and supplements, with sources and coverage.

    Use this instead of check_interactions when you need to explain the result
    rather than just display it. check_interactions returns a flat
    list; this returns what was checked, what each source said, and what could
    not be settled.

    HOW TO READ THE RESULT

    `pairs_checked[]` gives every pair a status, and three of them are
    different answers that a flat empty list cannot tell apart:

      finding                one or more grounded findings, listed in findings[]
      no_finding_in_sources  a source that covers this KIND of pair was
                             consulted and had nothing on it. Not a clean bill
                             of health: absence of a finding is not evidence of
                             safety.
      not_covered            NO source consulted covers this kind of pair, so
                             the pair was not assessed at all. Most
                             supplement-supplement pairs land here, because the
                             underlying data is drug-supplement data. Do not
                             report this as "no interaction found" — nothing
                             was checked.
      unresolved             at least one item did not resolve to a known drug
                             or supplement, so nothing could be checked for it.

    `resolved_items[]` says what each submitted string resolved to. A near-miss
    name comes back as `ambiguous` with candidates rather than being silently
    swapped for a real drug, so check this before trusting the rest.

    `findings[].basis.level` says how closely the source matches what was
    submitted: "formulation" (the source names the exact form, e.g. magnesium
    oxide), "ingredient" (names the ingredient, not the form), or "class"
    (names only a broader class the ingredient belongs to). A class-level
    finding is a weaker statement about this specific product; say so.

    `findings[].conditions.timing` and `.food` are three-state:
    "documented_effect", "documented_no_effect", or "not_documented". A source
    that is simply silent gives "not_documented", which is NOT a statement that
    timing or food does not matter.

    `findings[].references[]` carries the exact document, its version,
    effective date and the verbatim passage the finding rests on. Quote from
    `passage` rather than paraphrasing.

    `unresolved_questions[]` is what the assessment could not settle, such as
    whether the medication is taken with food when a finding depends on it.
    Surface these rather than dropping them.

    Nothing here is generated or inferred: every finding quotes a source that
    was actually consulted. Informational only, not medical advice.

    Counts as one API call no matter how many pairs are evaluated.

    Args:
        items: 2-10 drug and/or supplement names. Supplement forms are
            understood, e.g. ["calcium citrate", "magnesium glycinate",
            "dolutegravir"].
        goals: Optional free-text goals the routine is meant to serve, e.g.
            ["sleep"]. Evidence claims are reported per goal, and each claim
            says which formulations it applies to.
        with_food: Whether the medication is taken with food. Leave as None if
            unknown; the response will say when a finding depends on it.
        medication_timing: "fixed" if the medication's dose time cannot move,
            "flexible" if it can. Leave as None if unknown.
        class_matching: Off by default. When on, a drug also matches the
            therapeutic classes a supplement record names, not only the drug
            names it lists — escitalopram against a record that says "SSRIs
            (sertraline, fluoxetine, paroxetine, citalopram)". Those findings
            carry basis.level "class" and name the class they rest on, so they
            are always distinguishable from an explicit match. Turning it on
            widens what the API asserts; say so if you rely on it.
    """
    if len(items) < 2:
        return {"error": "too_few_items", "detail": "Provide at least 2 items to compare."}
    if len(items) > 10:
        return {"error": "too_many_items", "detail": "Provide at most 10 items."}
    if medication_timing is not None and medication_timing not in ("fixed", "flexible"):
        return {
            "error": "invalid_medication_timing",
            "detail": "medication_timing must be 'fixed', 'flexible', or omitted.",
        }

    body: dict[str, Any] = {
        "items": [item.strip() for item in items if item and item.strip()],
        "context": {
            "medication_timing": medication_timing,
            "with_food": with_food,
        },
        "options": {"class_matching": class_matching},
    }
    if goals:
        body["goals"] = [goal.strip() for goal in goals if goal and goal.strip()]

    return await _post("/api/v1/interactions/assess", body)


@mcp.tool()
async def get_usage() -> dict[str, Any]:
    """Show this API key's current billing period usage and plan limits."""
    return await _get("/api/v1/billing/usage")


def run_http() -> None:
    """Serve over streamable-HTTP with CORS + Smithery config middleware.

    Listens on $PORT (Smithery sets this; defaults to 8080) at /mcp.
    """
    import uvicorn
    from starlette.middleware.cors import CORSMiddleware

    from ._smithery import SmitheryConfigMiddleware

    app = mcp.streamable_http_app()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
        max_age=86400,
    )
    app = SmitheryConfigMiddleware(app)

    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")


def main() -> None:
    """Run the MCP server. Use --http for streamable-HTTP, otherwise stdio."""
    if "--http" in sys.argv:
        run_http()
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
