"""The one client to the app: every call the agent makes to it, with the agent key
sent on each request."""

import time
from collections.abc import Callable
from http import HTTPStatus
from typing import Any

import httpx

from agent import settings

TIMEOUT = 60
RUN_STOPPED = "isn't running"
# How long to wait before each new try when the app is throttled (a 429), in seconds.
THROTTLE_WAITS = (1, 2, 4, 8)

# The app's operations the claim agent's tools use: method and path by operationId.
OPERATIONS = {
    "get_claim": ("GET", "/agent/claims/{claim_id}"),
    "get_policy": ("GET", "/agent/claims/{claim_id}/policy"),
    "get_claim_history": ("GET", "/agent/claims/{claim_id}/history"),
    "calculate_payout": ("POST", "/agent/claims/{claim_id}/payout"),
    "record_decision": ("POST", "/agent/claims/{claim_id}/decision"),
    "pay_claim": ("POST", "/agent/claims/{claim_id}/payment"),
}


class AppError(Exception):
    """The app refused or couldn't do something: its status and its plain sentence."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail

    @property
    def run_stopped(self) -> bool:
        """Whether the app turned the call away because its run has stopped."""
        return self.status == HTTPStatus.CONFLICT and RUN_STOPPED in self.detail


class AppRateLimited(AppError):
    """The app was throttled, and still was after the waits: a transient error."""


def app_error(status: int, detail: str) -> AppError:
    """The error for an app's failed answer: a 429 is a rate limit."""
    if status == HTTPStatus.TOO_MANY_REQUESTS:
        return AppRateLimited(status, detail)
    return AppError(status, detail)


def waited_out[T](send: Callable[[], T]) -> T:
    """Send a call to the app, on either route, and when the app is throttled wait
    and send it again. A throttle that outlasts the waits is raised."""
    for wait in THROTTLE_WAITS:
        try:
            return send()
        except AppRateLimited:
            time.sleep(wait)
    return send()


def detail_of(response: httpx.Response) -> str:
    """The sentence a failed response carries."""
    try:
        detail = response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        return response.text or f"The app answered {response.status_code}."
    return detail if isinstance(detail, str) else str(detail)


class App:
    """The app over HTTP, at CLAIMS_AGENT_API unless a client is given."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(
            base_url=settings.api_url(), timeout=TIMEOUT
        )

    def request(self, method: str, path: str, body: dict[str, Any] | None = None):
        """Send one request with the agent key, and return its parsed answer, or
        none for a 204. A throttled request is waited out, and any other failure is
        an AppError."""
        return waited_out(lambda: self.send(method, path, body))

    def send(self, method: str, path: str, body: dict[str, Any] | None) -> Any:
        """Send one request, once."""
        response = self.client.request(
            method, path, json=body, headers={"X-API-Key": settings.api_key()}
        )
        if response.is_error:
            raise app_error(response.status_code, detail_of(response))
        return (
            None if response.status_code == HTTPStatus.NO_CONTENT else response.json()
        )

    def call(self, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one of the claim agent's six operations, by operationId. The claim
        id goes in the path and the rest in the body."""
        method, path = OPERATIONS[operation]
        rest = {key: value for key, value in inputs.items() if key != "claim_id"}
        route = path.format(claim_id=inputs["claim_id"])
        return self.request(method, route, rest if method == "POST" else None)

    def start_claim(
        self, claim_id: str, agent_version: str, trace_id: str, run_id: int | None
    ) -> dict[str, Any]:
        """Open a new attempt on the claim, or resume its unclosed one."""
        body = {"agent_version": agent_version, "trace_id": trace_id, "run_id": run_id}
        return self.request("POST", f"/agent/claims/{claim_id}/start", body)

    def fail_claim(self, claim_id: str, error: str) -> dict[str, Any]:
        """Close the claim's open attempt as failed."""
        return self.request("POST", f"/agent/claims/{claim_id}/fail", {"error": error})

    def record_model_call(
        self, claim_id: str, input_tokens: int, output_tokens: int, cost: float
    ) -> dict[str, Any]:
        """Add one model call's tokens and cost to the attempt."""
        body = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost": cost,
        }
        return self.request("POST", f"/agent/claims/{claim_id}/model-calls", body)

    def record_step(self, claim_id: str, step: dict[str, Any]) -> dict[str, Any]:
        """Record one step on the claim's attempt."""
        return self.request("POST", f"/agent/claims/{claim_id}/steps", step)

    def next_run(self, route: str) -> dict[str, Any] | None:
        """Poll for the oldest requested run, or none."""
        return self.request("POST", "/agent/runs/next", {"route": route})

    def finish_run(self, run_id: int) -> dict[str, Any]:
        """Finish a running run."""
        return self.request("POST", f"/agent/runs/{run_id}/finish")

    def stop_runs(self) -> list[int]:
        """Mark every running run stopped."""
        return self.request("POST", "/agent/runs/stop")
