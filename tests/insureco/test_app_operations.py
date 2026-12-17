"""The one table of the app's six operations: it matches the app's own routes, and
each call is sent with the claim id in the path and the rest in a POST's body."""

from fastapi.routing import APIRoute, iter_route_contexts

from backend.main import app
from insureco.app_operations import (
    OPERATIONS,
    AppRequest,
    failure_text,
    request_of,
    status_of,
)


def test_each_operation_is_the_apps_own_route():
    routes = {
        context.route.operation_id: (method, context.path)
        for context in iter_route_contexts(app.routes)
        if isinstance(context.route, APIRoute)
        and context.route.operation_id in OPERATIONS
        for method in context.route.methods or ()
    }

    assert routes == OPERATIONS


def test_a_get_sends_no_body_and_a_post_sends_the_rest():
    asked = request_of("get_policy", {"claim_id": "CLM-1", "extra": 1})
    paid = request_of("pay_claim", {"claim_id": "CLM-1"})
    decided = request_of("record_decision", {"claim_id": "CLM-1", "outcome": "x"})

    assert asked == AppRequest("GET", "/agent/claims/CLM-1/policy", None)
    assert paid == AppRequest("POST", "/agent/claims/CLM-1/payment", {})
    assert decided.body == {"outcome": "x"}


def test_the_status_is_read_wherever_the_gateway_puts_the_failure():
    failed = failure_text(422, '{"detail":"No."}')

    assert status_of(failed) == 422
    assert status_of(f"Lambda function error: {failed}") == 422
    assert status_of(failure_text(503, "")) == 503
    assert status_of("There is no tool app___steal here.") is None
