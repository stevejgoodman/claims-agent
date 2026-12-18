"""The Gateway route: a claim worked through a stand-in Gateway, every answer the
Gateway can give, tokens per attempt, and the trace carried on each request."""

import re
from typing import Any

import pytest
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.checkpoint.memory import InMemorySaver
from mcp.types import CallToolResult, TextContent
from sqlalchemy import insert, select

from agent.app import AppError
from agent.gateway import (
    POLICY_SESSION,
    GatewayRoute,
    expected_tools,
    message_of,
    policy_session_of,
)
from agent.harness import Harness, Models
from agent.persistence import Persistence
from agent.routes import Direct, GatewayFailed, Target
from agent.tokens import AttemptToken
from backend.database import attempts, now, setting_changes
from backend.places import queue
from insureco.app_operations import failure_text
from tests.agent.helpers import call, context_for, run_tools, steps_of, the_reply
from tests.agent.stand_in_gateway import StandInCognito, StandInGateway
from tests.agent.stubs import Screener, Script, approval, decline
from tests.agent.test_claim_graph import customer_of, decision_of, payment_of

TOOL_KINDS = {"tool_call", "lookup", "memory_search", "refusal"}
ROUTE_PREFIXES = ("app___", "context___", "memory___")


@pytest.fixture
def cognito() -> StandInCognito:
    return StandInCognito()


@pytest.fixture
def gateway(client, store) -> StandInGateway:
    return StandInGateway(client, store)


@pytest.fixture
def route(gateway, cognito) -> GatewayRoute:
    tokens = cognito.cognito()
    return GatewayRoute(
        gateway.server(), tokens, AttemptToken(tokens, {}), "start-up-session"
    )


@pytest.fixture
def harness(app, store, route):
    def make(steps, saver=None) -> Harness:
        kept = Persistence(saver or InMemorySaver(), store)
        return Harness(app, kept, Models(Script(steps=steps), Screener()), route)

    return make


@pytest.fixture
def claim_id(app, queued) -> str:
    app.start_claim(queued, "test@abc", "trace", None)
    return queued


@pytest.fixture
def context(app, claim_id, route):
    """The claim agent's context on the Gateway route."""
    return context_for(app, claim_id, route=route)


def tool_lines(seeded, claim_id: str) -> list[str]:
    return [
        step["line"]
        for step in steps_of(seeded, claim_id)
        if step["kind"] in TOOL_KINDS
    ]


def calls_made(gateway: StandInGateway) -> list[dict[str, Any]]:
    """The requests that called a tool, with their headers."""
    return [
        request
        for request in gateway.requests
        if request["message"].get("method") == "tools/call"
    ]


def attempt_of(seeded, claim_id: str) -> dict:
    query = select(attempts).where(attempts.c.claim_id == claim_id)
    with seeded.connect() as db:
        return dict(db.execute(query).mappings().one())


# A claim worked end to end


def test_an_approval_is_decided_and_paid_through_the_gateway(
    harness, gateway, seeded, queued
):
    outcome = harness(approval()).work(queued, None, evaluation=False)

    assert not outcome.failed, outcome.line
    assert outcome.line.startswith(f"{queued}  approve  $")
    assert payment_of(seeded, queued)["state"] == "paid"
    assert gateway.called[-1] == "app___pay_claim"
    lines = tool_lines(seeded, queued)
    assert lines
    assert all(line.startswith(ROUTE_PREFIXES) for line in lines)


def test_a_decline_is_decided_through_the_gateway(harness, gateway, seeded, queued):
    outcome = harness(decline()).work(queued, None, evaluation=False)

    assert outcome.line == f"{queued}  decline  $0.00"
    assert "app___pay_claim" not in gateway.called
    assert [line.split("(")[0] for line in tool_lines(seeded, queued)] == [
        "app___get_claim",
        "app___record_decision",
    ]


def test_an_approval_over_the_limit_is_held_through_the_gateway(
    harness, gateway, seeded, queued
):
    with seeded.begin() as db:
        db.execute(
            insert(setting_changes).values(
                name="approval_limit", value=1.0, changed_by=None, changed_at=now()
            )
        )
    outcome = harness(approval()).work(queued, None, evaluation=False)

    assert payment_of(seeded, queued)["state"] == "held"
    assert outcome.line.endswith("waiting for sign-off")
    assert gateway.called[-1] == "app___pay_claim"


def test_lookups_and_memory_go_to_their_targets(context, gateway, seeded):
    messages = run_tools(
        context,
        call("lookup_term", "call-1", term="physician"),
        call("search_memory", "call-2", query="baggage"),
    )

    assert [m.status for m in messages] == ["success", "success"]
    assert gateway.called == ["context___lookup_term", "memory___search_memory"]
    recorded = steps_of(seeded, context.claim_id)
    assert [s["kind"] for s in recorded] == ["lookup", "memory_search"]
    assert recorded[0]["line"] == 'context___lookup_term(term="physician")'
    assert recorded[0]["sources"]


# Every answer the Gateway can give


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('{"errorMessage": "No.", "errorType": "AppFailed", "stackTrace": []}', "No."),
        ("Plain words from the Gateway.", "Plain words from the Gateway."),
        ('{"detail": "not a Lambda error"}', '{"detail": "not a Lambda error"}'),
        ('["errorMessage"]', '["errorMessage"]'),
        ('{"errorMessage": 3}', '{"errorMessage": 3}'),
    ],
)
def test_only_a_lambda_errors_message_is_kept(text, message):
    assert message_of(text) == message


def test_an_app_422_reaches_the_model_as_the_gateways_text(context, seeded):
    (message,) = run_tools(
        context,
        call("record_decision", decision="decline", payout=0, section="", reason="No."),
    )

    assert message.status == "error"
    assert str(message.content).startswith(
        "Client error: API request failed with status: 422 - "
    )
    assert "section 14" in message.content
    assert steps_of(seeded, context.claim_id)[-1]["error"] == message.content


def test_an_app_403_is_a_refusal_labelled_as_the_apps(context, gateway, seeded):
    text = failure_text(403, '{"detail":"That claim isn\'t yours."}')
    gateway.errors["app___get_policy"] = text
    (message,) = run_tools(context, call("get_policy"))

    assert message.content == text
    recorded = steps_of(seeded, context.claim_id)
    assert [s["kind"] for s in recorded] == ["refusal"]
    assert recorded[0]["line"] == f"app___get_policy refused by the app: {text}"


def test_a_stopped_runs_409_ends_the_work(context, gateway):
    gateway.errors["app___get_claim"] = failure_text(
        409, '{"detail":"Run 3 isn\'t running, so it can\'t work it."}'
    )

    with pytest.raises(AppError) as stopped:
        run_tools(context, call("get_claim"))
    assert stopped.value.run_stopped


def test_the_gateways_own_validation_reaches_the_model_word_for_word(
    context, gateway, seeded
):
    text = "Parameter validation failed: plan must be a string"
    gateway.errors["context___get_plan"] = text
    (message,) = run_tools(context, call("get_plan", plan="economy"))

    assert message.status == "error"
    assert message.content == text
    assert steps_of(seeded, context.claim_id)[-1]["kind"] == "lookup"
    assert steps_of(seeded, context.claim_id)[-1]["error"] == text


def test_a_lambdas_refusal_reaches_the_model_word_for_word(context):
    (message,) = run_tools(context, call("lookup_term", term="zeppelin"))

    assert message.status == "error"
    assert "doesn't define" in message.content


def test_a_policy_refusal_is_recorded_as_the_gateways(context, gateway, seeded, spans):
    gateway.refuse["app___get_policy"] = "Denied by the Gateway's policy"
    (message,) = run_tools(context, call("get_policy"))

    assert message.status == "error"
    assert message.content == "Refused by the Gateway: Denied by the Gateway's policy"
    recorded = steps_of(seeded, context.claim_id)
    assert [s["kind"] for s in recorded] == ["refusal"]
    assert recorded[0]["line"] == (
        "app___get_policy refused by the Gateway: Denied by the Gateway's policy"
    )
    (refusal,) = [s for s in spans.get_finished_spans() if s.name == "insureco.refusal"]
    assert refusal.attributes["insureco.source"] == "gateway"
    assert refusal.attributes["insureco.operation"] == "app___get_policy"


def test_a_refused_payment_is_left_pending_with_the_decision_kept(
    harness, gateway, seeded, queued, saver
):
    gateway.refuse["app___pay_claim"] = "Over the amount the Policy allows"
    outcome = harness(approval(), saver).work(queued, None, evaluation=False)

    assert not outcome.failed
    assert outcome.line.endswith("its payment refused by the Gateway")
    assert the_reply(saver) == (
        f"{outcome.line}. Policy wording 3. Covered delay with receipts."
    )
    assert decision_of(seeded, queued)["decision"] == "approve"
    assert payment_of(seeded, queued)["state"] == "pending"
    last = steps_of(seeded, queued)[-2]  # the memory save comes after it
    assert last["kind"] == "refusal"
    assert last["line"] == (
        "app___pay_claim refused by the Gateway: Over the amount the Policy allows"
    )


# Tokens


@pytest.mark.parametrize("status", [401, 403])
def test_a_401_or_403_gets_one_fresh_token_and_a_retry(
    context, gateway, cognito, status
):
    gateway.turn_away_with = status
    run_tools(context, call("get_claim"))
    gateway.turn_away = 1
    (message,) = run_tools(context, call("get_policy"))

    assert message.status == "success"
    assert len(cognito.forms) == 2
    assert calls_made(gateway)[-1]["headers"]["authorization"] == "Bearer token-2"
    sessions = {r["headers"][POLICY_SESSION] for r in calls_made(gateway)}
    assert len(sessions) == 1


@pytest.mark.parametrize("status", [401, 403])
def test_a_second_401_or_403_fails_the_attempt(
    harness, gateway, seeded, queued, status
):
    gateway.turn_away, gateway.turn_away_with = 2, status
    outcome = harness(approval()).work(queued, None, evaluation=False)

    assert outcome.failed
    assert "fresh token" in outcome.line
    assert attempt_of(seeded, queued)["state"] == "failed"


def test_a_dropped_connection_fails_the_attempt(harness, gateway, seeded, queued):
    gateway.drop = True
    outcome = harness(approval()).work(queued, None, evaluation=False)

    assert outcome.failed
    assert "Server disconnected" in outcome.line
    assert attempt_of(seeded, queued)["state"] == "failed"


def test_a_token_near_expiry_is_renewed_before_the_call(context, gateway, cognito):
    cognito.lifetime = 600
    run_tools(context, call("get_claim"))
    cognito.now = 299  # 301 s left: still good
    run_tools(context, call("get_policy"))
    cognito.now = 301  # 299 s left: renewed first
    run_tools(context, call("get_claim_history"))

    sent = [r["headers"]["authorization"] for r in calls_made(gateway)]
    assert sent == ["Bearer token-1", "Bearer token-1", "Bearer token-2"]


def test_each_token_is_asked_for_with_its_claim_and_customer(
    harness, cognito, seeded, queued
):
    harness(decline()).work(queued, None, evaluation=False)

    assert cognito.metadata == [
        {"claim_id": queued, "customer_id": customer_of(seeded, queued)}
    ]
    assert cognito.forms[0]["scope"] == "insureco/agent"
    assert cognito.forms[0]["grant_type"] == "client_credentials"


def test_a_resumed_attempt_gets_a_fresh_token_and_none_is_checkpointed(
    harness, gateway, cognito, seeded, queued
):
    saver = InMemorySaver()
    steps = approval()
    steps.insert(1, ModelRateLimitError("slow down"))
    worker = harness(steps, saver)
    with pytest.raises(ModelRateLimitError):
        worker.work(queued, None, evaluation=False)
    worker.work(queued, None, evaluation=False)

    assert attempt_of(seeded, queued)["state"] == "decided"
    sent = {r["headers"]["authorization"] for r in calls_made(gateway)}
    assert sent == {"Bearer token-1", "Bearer token-2"}
    assert "token-" not in repr(saver.storage)
    assert "token-" not in repr(saver.writes)


def test_each_call_carries_the_claims_traceparent(harness, gateway, seeded, queued):
    harness(decline()).work(queued, None, evaluation=False)

    trace_id = attempt_of(seeded, queued)["trace_id"]
    parents = [r["headers"].get("traceparent", "") for r in calls_made(gateway)]
    assert parents
    assert all(parent.split("-")[1] == trace_id for parent in parents)


def test_an_attempts_policy_session_is_its_own_and_the_header_takes_it():
    first = policy_session_of("CLM-0001/attempt-1-2026-12-17T10:00:00+00:00")
    again = policy_session_of("CLM-0001/attempt-1-2026-12-17T10:00:00+00:00")
    other = policy_session_of("CLM-0001/attempt-2-2026-12-17T11:00:00+00:00")

    assert first == again
    assert first != other
    assert re.fullmatch(r"[A-Za-z0-9-]{1,128}", first)


def test_every_call_of_an_attempt_carries_its_policy_session(
    harness, gateway, seeded, queued
):
    harness(approval()).work(queued, None, evaluation=False)

    assert gateway.called[0] == "app___get_claim"
    assert gateway.called[-1] == "app___pay_claim"
    sessions = {r["headers"].get(POLICY_SESSION) for r in calls_made(gateway)}
    assert len(sessions) == 1
    assert None not in sessions


def test_a_resumed_attempt_keeps_its_policy_session(harness, gateway, queued):
    saver = InMemorySaver()
    steps = approval()
    steps.insert(1, ModelRateLimitError("slow down"))
    worker = harness(steps, saver)
    with pytest.raises(ModelRateLimitError):
        worker.work(queued, None, evaluation=False)
    before = len(calls_made(gateway))
    worker.work(queued, None, evaluation=False)

    assert len(calls_made(gateway)) > before
    sessions = {r["headers"].get(POLICY_SESSION) for r in calls_made(gateway)}
    assert len(sessions) == 1
    assert None not in sessions


def test_the_direct_route_sends_no_policy_session(app, client, claim_id):
    sent: list[dict[str, str]] = []
    client.event_hooks["request"].append(lambda r: sent.append(dict(r.headers)))
    run_tools(context_for(app, claim_id), call("get_claim"))

    assert sent
    assert not any(POLICY_SESSION in headers for headers in sent)


# The same tools on both routes


class Recording(Script):
    bound: list[Any] = []

    def bind_tools(self, tools, **kwargs):
        self.bound = [convert_to_openai_tool(tool) for tool in tools]
        return self


def test_the_model_sees_the_same_tools_on_both_routes(app, store, route, seeded):
    with seeded.connect() as db:
        two = [row.claim_id for row in db.execute(queue().limit(2))]
    seen = []
    for on, claim in zip((Direct(app, store), route), two, strict=True):
        model = Recording(steps=decline())
        kept = Persistence(InMemorySaver(), store)
        outcome = Harness(app, kept, Models(model, Screener()), on).work(
            claim, None, evaluation=False
        )
        assert not outcome.failed, outcome.line
        seen.append(model.bound)

    assert seen[0]
    assert seen[0] == seen[1]


def test_the_gateway_lists_every_tool_the_worker_calls():
    assert len(expected_tools()) == 14
    assert "app___pay_claim" in expected_tools()


def test_the_route_names_calls_by_target():
    route = GatewayRoute(None, None, None, "s")  # ty: ignore[invalid-argument-type]
    assert route.name(Target.CONTEXT, "lookup_term") == "context___lookup_term"


def test_an_answer_that_isnt_json_fails(context):
    def not_json(name, inputs, headers):
        return CallToolResult(content=[TextContent(type="text", text="<html>")])

    route = context.route
    route.server.call = not_json
    with pytest.raises(GatewayFailed, match="no JSON"):
        route.call(Target.APP, "get_claim", {"claim_id": context.claim_id})
