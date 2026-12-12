"""Cognito's V3_0 pre-token-generation trigger for the agent's client: it copies the
claim and the customer an attempt works on, from the token request's
``aws_client_metadata``, into the access token's claims (ADR 0002).

The stack deploys this file as the function's inline code, so it imports only the
standard library.
"""

from typing import Any

CLAIMS = ("claim_id", "customer_id")


def handler(event: dict[str, Any], _context: Any) -> dict[str, Any]:
    """Add the claims the request's metadata names; a token asked for without them
    gets none."""
    metadata = event["request"].get("clientMetadata") or {}
    claims = {name: metadata[name] for name in CLAIMS if metadata.get(name)}
    event["response"]["claimsAndScopeOverrideDetails"] = {
        "accessTokenGeneration": {"claimsToAddOrOverride": claims}
    }
    return event
