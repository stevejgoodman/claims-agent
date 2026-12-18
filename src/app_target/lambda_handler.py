"""The app as the Gateway's `app` target: each tool call sent on to the app's
Function URL with the gateway key, so the app guards it as it guards the direct
route's calls.

A copy reads the gateway key from its secret once. An app's failed answer is raised
with the words the worker reads its status from."""

import os
from functools import cache
from typing import Any

import httpx

from insureco.app_operations import (
    API_KEY_HEADER,
    OPERATIONS,
    TIMEOUT,
    answer_of,
    failure_text,
    request_of,
)
from insureco.lambda_target import TOOL_NAME, ToolRefused
from insureco.names import (
    APP_URL_VARIABLE,
    ENV_VARIABLE,
    GATEWAY,
    agent_key_secret,
    operation_of,
)
from insureco.secret_store import Secrets, SecretsManager, required


class AppFailed(Exception):
    """The app answered with a 4xx or a 5xx."""


def app_client(
    secrets: Secrets,
    env_name: str,
    url: str,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """The app at its URL, sending the gateway key on every request."""
    key = required(secrets, agent_key_secret(env_name, GATEWAY))
    return httpx.Client(
        base_url=url,
        timeout=TIMEOUT,
        headers={API_KEY_HEADER: key},
        transport=transport,
    )


@cache
def deployed_app() -> httpx.Client:
    """The deployed app, made on a copy's first call."""
    return app_client(
        SecretsManager(), os.environ[ENV_VARIABLE], os.environ[APP_URL_VARIABLE]
    )


def forward(app: httpx.Client, tool: str, inputs: dict[str, Any]) -> Any:
    """Send one tool call to the app, and return its answer."""
    operation = operation_of(tool)
    if operation not in OPERATIONS:
        raise ToolRefused(f"There is no tool {tool} here.")
    if "claim_id" not in inputs:
        raise ToolRefused(f"{operation} needs a claim_id.")
    sent = request_of(operation, inputs)
    response = app.request(sent.method, sent.path, json=sent.body)
    if response.is_error:
        raise AppFailed(failure_text(response.status_code, response.text))
    return answer_of(response)


def handler(event: dict[str, Any], context: Any) -> Any:
    """Lambda's entry point: send the call the Gateway named on to the app."""
    return forward(deployed_app(), context.client_context.custom[TOOL_NAME], event)
