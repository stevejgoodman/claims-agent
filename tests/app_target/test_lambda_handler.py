"""The app as the Gateway's `app` target, called as the Gateway calls it, over a
stand-in app that records what it was sent."""

import json
from typing import Any

import httpx
import pytest

from agent.app import AppError, AppRateLimited
from agent.gateway import error_of
from app_target import lambda_handler
from app_target.lambda_handler import AppFailed, app_client, forward, handler
from insureco.app_operations import AppRequest
from insureco.lambda_target import ToolRefused
from tests.gateway_context import gateway_context
from tests.import_blocking import imports_without

URL = "https://app.example.com"
KEY = "gateway-key"
PAYOUT = {"benefit": "trip_delay", "lines": [], "paid_by_others": 0}
DECISION = {"outcome": "decline", "reason": "r"}
CALLS = [
    ("get_claim", {}, AppRequest("GET", "/agent/claims/CLM-1", None)),
    ("get_policy", {}, AppRequest("GET", "/agent/claims/CLM-1/policy", None)),
    ("get_claim_history", {}, AppRequest("GET", "/agent/claims/CLM-1/history", None)),
    (
        "calculate_payout",
        PAYOUT,
        AppRequest("POST", "/agent/claims/CLM-1/payout", PAYOUT),
    ),
    (
        "record_decision",
        DECISION,
        AppRequest("POST", "/agent/claims/CLM-1/decision", DECISION),
    ),
    ("pay_claim", {}, AppRequest("POST", "/agent/claims/CLM-1/payment", {})),
]


class Secrets:
    def read(self, name: str) -> str | None:
        assert name == "insureco-dev/agent-key/gateway"
        return KEY

    def write(self, name: str, value: str) -> None:
        raise AssertionError(f"{name} written")


class StandInApp:
    """An app that answers each request with a status and a body, and keeps it."""

    def __init__(self, status: int = 200, body: Any = None) -> None:
        self.status = status
        self.body = {"ok": True} if body is None else body
        self.sent: list[httpx.Request] = []

    def client(self) -> httpx.Client:
        return app_client(Secrets(), "dev", URL, httpx.MockTransport(self.answer))

    def answer(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return httpx.Response(self.status, json=self.body)


@pytest.mark.parametrize(("operation", "inputs", "expected"), CALLS)
def test_each_tool_is_sent_to_its_route_with_the_gateway_key(
    monkeypatch, operation, inputs, expected
):
    app = StandInApp(body={"claim_id": "CLM-1"})
    monkeypatch.setattr(lambda_handler, "deployed_app", app.client)
    event = {"claim_id": "CLM-1", **inputs}
    answer = handler(event, gateway_context(f"app___{operation}"))

    (sent,) = app.sent
    assert answer == {"claim_id": "CLM-1"}
    body = json.loads(sent.content) if sent.content else None
    assert AppRequest(sent.method, sent.url.path, body) == expected
    assert str(sent.url) == URL + expected.path
    assert sent.headers["x-api-key"] == KEY


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (403, AppError),
        (409, AppError),
        (422, AppError),
        (429, AppRateLimited),
        (500, AppError),
    ],
)
def test_an_apps_failure_reaches_the_worker_with_its_status(status, kind):
    app = StandInApp(status, {"detail": "No."})
    with pytest.raises(AppFailed) as failed:
        forward(app.client(), "app___get_claim", {"claim_id": "CLM-1"})

    text = str(failed.value)
    assert text.endswith(
        f'API request failed with status: {status} - {{"detail":"No."}}'
    )
    read = error_of(text)
    assert type(read) is kind
    assert isinstance(read, AppError)
    assert read.status == status


def test_an_unknown_tool_and_a_missing_claim_id_are_refused_plainly():
    app = StandInApp()
    with pytest.raises(ToolRefused, match="There is no tool app___steal here"):
        forward(app.client(), "app___steal", {"claim_id": "CLM-1"})
    with pytest.raises(ToolRefused, match="get_claim needs a claim_id"):
        forward(app.client(), "app___get_claim", {})
    assert app.sent == []


def test_a_claim_id_stays_one_segment_of_the_path():
    app = StandInApp()
    forward(app.client(), "app___get_claim", {"claim_id": "../runs/next"})

    assert app.sent[0].url.raw_path == b"/agent/claims/..%2Fruns%2Fnext"


def test_a_204_answers_none():
    app = StandInApp(204, {})
    assert forward(app.client(), "app___pay_claim", {"claim_id": "CLM-1"}) is None


def test_a_copy_reads_the_key_once_from_its_environments_secret(monkeypatch):
    reads: list[str] = []

    class Counting(Secrets):
        def read(self, name: str) -> str | None:
            reads.append(name)
            return super().read(name)

    monkeypatch.setenv("INSURECO_ENV", "dev")
    monkeypatch.setenv("INSURECO_APP_URL", URL)
    monkeypatch.setattr(lambda_handler, "SecretsManager", Counting)
    lambda_handler.deployed_app.cache_clear()
    try:
        first, again = lambda_handler.deployed_app(), lambda_handler.deployed_app()
    finally:
        lambda_handler.deployed_app.cache_clear()

    assert first is again
    assert reads == ["insureco-dev/agent-key/gateway"]
    assert str(first.base_url) == URL


def test_the_handler_imports_with_only_what_its_zip_holds():
    blocked = ("agent", "backend", "fastapi", "sqlalchemy", "langchain_core")
    assert imports_without("app_target.lambda_handler", blocked) == ""
