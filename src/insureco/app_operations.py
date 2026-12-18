"""The app's six operations that the claim agent's tools and its payment call use,
and how they are sent and answered, for the worker's direct route and the
Gateway's app target alike."""

import re
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

API_KEY_HEADER = "X-API-Key"
TIMEOUT = 60
# How the Gateway's app target passes on an app's failed answer, "Client error: API
# request failed with status: 422 - {...}" or "Server error: …" for a 5xx, and how
# the worker reads the status back from it, wherever the Gateway puts it in its text.
FAILED = "{kind} error: API request failed with status: {status} - {body}"
FAILED_STATUS = re.compile(
    r"(?:Client|Server) error: API request failed with status: (\d{3})\b"
)

# Method and path by operationId.
OPERATIONS = {
    "get_claim": ("GET", "/agent/claims/{claim_id}"),
    "get_policy": ("GET", "/agent/claims/{claim_id}/policy"),
    "get_claim_history": ("GET", "/agent/claims/{claim_id}/history"),
    "calculate_payout": ("POST", "/agent/claims/{claim_id}/payout"),
    "record_decision": ("POST", "/agent/claims/{claim_id}/decision"),
    "pay_claim": ("POST", "/agent/claims/{claim_id}/payment"),
}


@dataclass(frozen=True)
class AppRequest:
    """One call to an operation, as the app takes it."""

    method: str
    path: str
    body: dict[str, Any] | None


def request_of(operation: str, inputs: dict[str, Any]) -> AppRequest:
    """The request for an operation's inputs: the claim id goes in the path,
    encoded so it stays one segment, and the rest in the body of a POST."""
    method, path = OPERATIONS[operation]
    rest = {key: value for key, value in inputs.items() if key != "claim_id"}
    return AppRequest(
        method,
        path.format(claim_id=quote(str(inputs["claim_id"]), safe="")),
        rest if method == "POST" else None,
    )


def answer_of(response: httpx.Response) -> Any:
    """A successful answer's JSON, or none for a 204."""
    return None if response.status_code == HTTPStatus.NO_CONTENT else response.json()


def failure_text(status: int, body: str) -> str:
    """An app's failed answer as the Gateway's app target passes it on."""
    kind = "Server" if status >= HTTPStatus.INTERNAL_SERVER_ERROR else "Client"
    return FAILED.format(kind=kind, status=status, body=body)


def status_of(text: str) -> int | None:
    """The app's status in a failure the Gateway passed on, or none when no app
    answered."""
    found = FAILED_STATUS.search(text)
    return int(found.group(1)) if found else None
