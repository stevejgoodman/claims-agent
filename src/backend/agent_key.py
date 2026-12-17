"""The agent key: the secret the agent sends in X-API-Key to identify itself.

The app accepts two keys with the same rights, one for each route the agent's calls
take: AGENT_DIRECT_KEY straight to the app, AGENT_GATEWAY_KEY through the Gateway.
They are read from the environment on each request and checked in memory.
"""

import logging
import os
import secrets

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from insureco.app_operations import API_KEY_HEADER
from insureco.names import DIRECT, GATEWAY

KEYS = {DIRECT: "AGENT_DIRECT_KEY", GATEWAY: "AGENT_GATEWAY_KEY"}
NEEDS_THE_KEY = "This needs the agent's API key."

log = logging.getLogger(__name__)
agent_key_header = APIKeyHeader(name=API_KEY_HEADER, auto_error=False)


def key_used(key: str | None) -> str | None:
    """Name the route whose key this is, or None.

    The key is compared with both keys every time, in constant time. A key whose
    variable is unset or empty matches nothing.
    """
    given = (key or "").encode()
    matches = {
        route: bool(expected) and secrets.compare_digest(given, expected.encode())
        for route, expected in ((r, os.getenv(v, "")) for r, v in KEYS.items())
    }
    return next((route for route, matched in matches.items() if matched), None)


def the_agent(request: Request, key: str | None = Security(agent_key_header)) -> None:
    """Let through a request with an agent key, and refuse any other with a 401."""
    route = key_used(key)
    if route is None:
        raise HTTPException(401, NEEDS_THE_KEY, headers={"WWW-Authenticate": "APIKey"})
    log.info("%s %s with the %s key", request.method, request.url.path, route)
