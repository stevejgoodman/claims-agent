"""The six operations the claim agent's tools and its payment call, as an OpenAPI
document built from the app's own routes, which the Gateway's app target's tool
schemas are made from at synth (ADR 0011). Security schemes are left out, since
the app target's function sends the key itself."""

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute, iter_route_contexts

from insureco.app_operations import OPERATIONS


def gateway_openapi(app: FastAPI) -> dict[str, Any]:
    """Build the OpenAPI document for the six operations."""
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
    )
    document["components"].pop("securitySchemes", None)
    for operations in document["paths"].values():
        for operation in operations.values():
            operation.pop("security", None)
    return document
