"""The app's six operations that the claim agent's tools and its payment call use,
for the worker's direct route and the Gateway's app target alike."""

from dataclasses import dataclass
from typing import Any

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
    """The request for an operation's inputs: the claim id goes in the path and
    the rest in the body of a POST."""
    method, path = OPERATIONS[operation]
    rest = {key: value for key, value in inputs.items() if key != "claim_id"}
    return AppRequest(
        method,
        path.format(claim_id=inputs["claim_id"]),
        rest if method == "POST" else None,
    )
