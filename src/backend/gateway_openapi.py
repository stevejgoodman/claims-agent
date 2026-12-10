"""The Gateway's OpenAPI file: the six operations the claim agent's tools and its
payment call, built from the app's own routes.

Security schemes are left out, since the Gateway's credential provider sends the
key itself. Brief 5 builds the same file at synth with the deployed server URL.
"""

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute, iter_route_contexts

OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


def gateway_openapi(app: FastAPI, server_url: str) -> dict[str, Any]:
    """Build the Gateway's OpenAPI file for the six operations at a server URL.

    The URL's trailing slash is dropped, since every path starts with one.
    """
    routes = [
        context
        for context in iter_route_contexts(app.routes)
        if isinstance(context.route, APIRoute)
        and context.route.operation_id in OPERATIONS
    ]
    document = get_openapi(
        title=f"{app.title}: the claim agent's tools",
        version=app.version,
        routes=routes,
        servers=[{"url": server_url.rstrip("/")}],
    )
    document["components"].pop("securitySchemes", None)
    for operations in document["paths"].values():
        for operation in operations.values():
            operation.pop("security", None)
    return document
