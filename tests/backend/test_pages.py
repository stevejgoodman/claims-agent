"""The `/api` reads behind the handler pages: the queue, the run status, the latest
dispatch, the evaluations, a claim in full, and the settings."""

from datetime import datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import select

from backend.api_routes import router
from backend.api_rules import rule_breaks
from backend.database import claims, labeled_set_claims, now
from backend.enums import (
    AttemptState,
    DecisionKind,
    LabeledSet,
    PaymentState,
    Place,
    Route,
    RunKind,
    RunStatus,
)
from tests.backend.builders import (
    add_attempt,
    add_decision,
    add_payment,
    add_run,
    handler_approvals,
    run_of,
    worker_seen,
)

CLAIM = "CLM-1001"  # Premium, one traveler, a trip cost of $3,100
WORDING = {
    "file": "policy-wording.md",
    "system": "Policy admin",
    "owner": "Product",
    "reviewed": "2026-03-01",
}
MANUAL = {
    "file": "claims-manual.md",
    "system": "Claims ops",
    "owner": "Claims",
    "reviewed": "2026-02-01",
}


def get(browser, path: str):
    response = browser.get(path)
    assert response.status_code == 200, response.text
    return response.json()


# --- The queue ---


def set_a_in_queue_order(seeded) -> list[str]:
    query = (
        select(claims.c.claim_id)
        .join(labeled_set_claims, labeled_set_claims.c.claim_id == claims.c.claim_id)
        .where(labeled_set_claims.c.labeled_set == LabeledSet.A)
        .order_by(claims.c.submitted_on, claims.c.claim_id)
    )
    with seeded.connect() as db:
        return list(db.execute(query).scalars())


def test_the_queue_holds_set_as_claims_in_order_and_no_copy(signed_in, seeded, copy_of):
    copy_id = copy_of(CLAIM)
    queue = get(signed_in, "/api/queue")
    ids = [claim["claim_id"] for claim in queue]
    assert len(ids) == 50
    assert ids == set_a_in_queue_order(seeded)
    assert copy_id not in ids
    assert {claim["place"] for claim in queue} == {Place.WAITING}
    assert queue[0]["decision"] is None


def test_the_queue_shows_a_decision_and_its_payout(signed_in, seeded):
    with seeded.begin() as db:
        attempt = add_attempt(db, CLAIM, 1, AttemptState.DECIDED)
        add_decision(db, CLAIM, attempt, DecisionKind.APPROVE, payout=400.0)
        add_payment(db, CLAIM, PaymentState.PAID, amount=400.0)
    claim = next(c for c in get(signed_in, "/api/queue") if c["claim_id"] == CLAIM)
    assert (claim["place"], claim["decision"], claim["payout"]) == (
        Place.DECIDED,
        DecisionKind.APPROVE,
        400.0,
    )


# --- The run status ---


def test_before_any_run_there_is_none_and_the_worker_is_offline(signed_in):
    assert get(signed_in, "/api/runs/current") == {
        "run": None,
        "worker": {"last_seen_at": None, "route": None, "online": False},
    }


@pytest.mark.parametrize(("seconds_ago", "online"), [(29, True), (31, False)])
def test_the_status_shows_the_latest_run_and_the_worker(
    signed_in, seeded, seconds_ago, online
):
    seen = now() - timedelta(seconds=seconds_ago)
    with seeded.begin() as db:
        add_run(db, status=RunStatus.FINISHED)
        latest = add_run(
            db, RunKind.EVALUATION, labeled_set=LabeledSet.B, route=Route.GATEWAY
        )
        worker_seen(db, seen, Route.GATEWAY)
    status = get(signed_in, "/api/runs/current")
    run, worker_now = status["run"], status["worker"]
    assert (run["run_id"], run["status"], run["route"]) == (
        latest,
        RunStatus.RUNNING,
        Route.GATEWAY,
    )
    assert run["started_by_name"] == "Dana Whitfield"
    assert datetime.fromisoformat(worker_now["last_seen_at"]) == seen
    assert (worker_now["route"], worker_now["online"]) == (Route.GATEWAY, online)


def test_a_requested_run_has_no_route_yet(signed_in, seeded):
    with seeded.begin() as db:
        add_run(db, status=RunStatus.REQUESTED)
    run = get(signed_in, "/api/runs/current")["run"]
    assert (run["status"], run["route"]) == (RunStatus.REQUESTED, None)


# --- The latest dispatch ---


def test_before_any_dispatch_there_is_none(signed_in, seeded):
    with seeded.begin() as db:
        add_run(db, RunKind.EVALUATION, labeled_set=LabeledSet.B)
    assert get(signed_in, "/api/dispatches/latest") is None


def test_the_latest_dispatch_has_its_claims_cost_time_and_summary(
    signed_in, client, seeded
):
    started = now() - timedelta(seconds=90)
    with seeded.begin() as db:
        add_run(db, status=RunStatus.FINISHED, claim_ids=("CLM-1003",))
        # Worked in this order, not in claim id order
        run_id = add_run(db, claim_ids=("CLM-1002", CLAIM), started_at=started)
        attempt = add_attempt(
            db,
            CLAIM,
            1,
            AttemptState.DECIDED,
            run_id=run_id,
            cost=0.25,
            started_at=started + timedelta(seconds=10),
            ended_at=started + timedelta(seconds=40),
        )
        add_decision(db, CLAIM, attempt, DecisionKind.DECLINE)
    page = get(signed_in, "/api/dispatches/latest")
    assert page["run"]["run_id"] == run_id
    assert page["run"]["summary"] is None
    waiting, declined = page["claims"]
    assert (waiting["claim_id"], waiting["place"]) == ("CLM-1002", Place.WAITING)
    assert (waiting["cost"], waiting["seconds"]) == (0.0, 0.0)
    assert (declined["claim_id"], declined["place"]) == (CLAIM, Place.DECIDED)
    assert declined["cost"] == 0.25
    assert declined["seconds"] == pytest.approx(30)
    assert page["cost"] == 0.25
    assert page["seconds"] >= 90
    assert client.post(f"/agent/runs/{run_id}/finish").status_code == 200
    summary = get(signed_in, "/api/dispatches/latest")["run"]["summary"]
    assert (summary["declined"], summary["for_next_dispatch"]) == (1, ["CLM-1002"])


# --- The evaluations ---


def test_evaluations_are_newest_first_and_a_stopped_one_has_no_measures(
    signed_in, client, seeded, copy_of, set_b_claim
):
    with seeded.begin() as db:
        stopped = add_run(
            db, RunKind.EVALUATION, RunStatus.STOPPED, labeled_set=LabeledSet.B
        )
        add_run(db, status=RunStatus.FINISHED)
    finished = run_of(seeded, copy_of(set_b_claim))
    assert client.post(f"/agent/runs/{finished}/finish").status_code == 200
    listed = get(signed_in, "/api/evaluations")
    assert [run["run_id"] for run in listed] == [finished, stopped]
    assert listed[0]["measures"] is not None
    assert listed[1]["measures"] is None


def test_an_evaluation_puts_each_copy_beside_its_handlers_decision(
    signed_in, seeded, copy_of
):
    right_one, missed_one = handler_approvals(seeded, 2)
    decided, undecided = (copy_of(row["claim_id"]) for row in (right_one, missed_one))
    run_id = run_of(seeded, decided)
    with seeded.begin() as db:
        attempt = add_attempt(db, decided, 1, AttemptState.DECIDED, run_id=run_id)
        add_decision(
            db, decided, attempt, DecisionKind.APPROVE, payout=right_one["payout"]
        )
    page = get(signed_in, f"/api/evaluations/{run_id}")
    assert page["run"]["run_id"] == run_id
    assert [
        (c["claim_id"], c["source_claim_id"], c["handler_decision"], c["right"])
        for c in page["claims"]
    ] == [
        (decided, right_one["claim_id"], DecisionKind.APPROVE, True),
        # A copy with no Decision counts as a referral, so it misses an approval
        (undecided, missed_one["claim_id"], DecisionKind.APPROVE, False),
    ]


def test_a_dispatch_isnt_an_evaluation(signed_in, seeded):
    with seeded.begin() as db:
        run_id = add_run(db)
    response = signed_in.get(f"/api/evaluations/{run_id}")
    assert response.status_code == 404
    assert response.json()["detail"] == f"Evaluation {run_id} wasn't found."


def test_an_unknown_evaluation_gets_the_same_404(signed_in):
    response = signed_in.get("/api/evaluations/999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Evaluation 999 wasn't found."


# --- A claim in full ---


def lookup(client, step_id: str, line: str, *sources: dict) -> None:
    body = {
        "step_id": step_id,
        "kind": "lookup",
        "line": line,
        "sources": list(sources),
        "result": None,
        "error": None,
    }
    response = client.post(f"/agent/claims/{CLAIM}/steps", json=body)
    assert response.status_code == 200, response.text


@pytest.fixture
def approved(client, start):
    """CLM-1001 failed once, then approved and paid on a second attempt that looked
    the policy wording up twice and the claims manual once."""
    start(CLAIM, trace_id="trace-1")
    failed = client.post(f"/agent/claims/{CLAIM}/fail", json={"error": "Timed out."})
    assert failed.status_code == 200, failed.text
    start(CLAIM, trace_id="trace-2")
    model_call = {"input_tokens": 1200, "output_tokens": 300, "cost": 0.02}
    called = client.post(f"/agent/claims/{CLAIM}/model-calls", json=model_call)
    assert called.status_code == 200, called.text
    lookup(client, "s1", "Looked up trip delay cover", WORDING)
    lookup(client, "s2", "Looked up the evidence rules", MANUAL, WORDING)
    lines = [
        {
            "description": "Prepaid tour",
            "amount": 340.0,
            "quantity": 1,
            "kind": "expense",
            "nights": 0,
            "hours": 0,
        }
    ]
    payout = {"benefit": "trip_delay", "lines": lines, "paid_by_others": 0}
    assert client.post(f"/agent/claims/{CLAIM}/payout", json=payout).status_code == 200
    decision = {
        "decision": "approve",
        "payout": 340.0,
        "section": "Policy wording, section 3",
        "reason": "The delay was covered and the receipts are on file.",
        "decided_by": "claim-agent@test",
    }
    recorded = client.post(f"/agent/claims/{CLAIM}/decision", json=decision)
    assert recorded.status_code == 200, recorded.text
    paid = client.post(f"/agent/claims/{CLAIM}/payment", json={"amount": 340.0})
    assert paid.status_code == 200, paid.text


def test_a_claim_page_has_the_decision_payment_and_attempts(signed_in, approved):
    page = get(signed_in, f"/api/claims/{CLAIM}")
    assert page["place"] == Place.DECIDED
    assert page["decision"]["calculation"] == [
        {"description": "Prepaid tour", "amount": 340.0}
    ]
    assert page["payment"]["state"] == PaymentState.PAID
    first, second = page["attempts"]
    assert (first["state"], first["error"], first["trace_id"]) == (
        AttemptState.FAILED,
        "Timed out.",
        "trace-1",
    )
    assert (second["state"], second["trace_id"]) == (AttemptState.DECIDED, "trace-2")
    assert (first["cost"], second["cost"]) == (0.0, 0.02)
    assert 0 <= second["seconds"] < 60
    assert first["steps"] == []
    assert [step["step_id"] for step in second["steps"]] == ["s1", "s2"]
    assert (page["source_claim_id"], page["run_id"]) == (None, None)


def test_context_used_lists_each_file_once(signed_in, approved):
    page = get(signed_in, f"/api/claims/{CLAIM}")
    assert page["context_used"] == [
        {
            **WORDING,
            "found_by": ["Looked up trip delay cover", "Looked up the evidence rules"],
        },
        {**MANUAL, "found_by": ["Looked up the evidence rules"]},
    ]


def test_a_copys_page_names_its_original_and_its_evaluation(signed_in, seeded, copy_of):
    copy_id = copy_of(CLAIM)
    page = get(signed_in, f"/api/claims/{copy_id}")
    assert page["source_claim_id"] == CLAIM
    assert page["run_id"] == run_of(seeded, copy_id)
    assert (page["attempts"], page["context_used"]) == ([], [])


def test_an_attempt_a_stopped_run_left_counts_only_to_the_runs_end(signed_in, seeded):
    started = now() - timedelta(hours=1)
    with seeded.begin() as db:
        run_id = add_run(
            db,
            status=RunStatus.STOPPED,
            claim_ids=(CLAIM,),
            started_at=started,
            ended_at=started + timedelta(seconds=45),
        )
        add_attempt(
            db, CLAIM, 1, AttemptState.UNCLOSED, run_id=run_id, started_at=started
        )
    [attempt] = get(signed_in, f"/api/claims/{CLAIM}")["attempts"]
    assert attempt["seconds"] == pytest.approx(45)


def test_an_unknown_claim_gets_a_404(signed_in):
    assert signed_in.get("/api/claims/CLM-0000").status_code == 404


# --- The settings ---


def test_the_settings_show_each_change_newest_first(signed_in):
    response = signed_in.put(
        "/api/settings/approval-limit", json={"approval_limit": 800}
    )
    assert response.status_code == 200, response.text
    settings = get(signed_in, "/api/settings")
    assert settings["approval_limit"] == 800.0
    changed, seed_change = settings["changes"]
    assert (changed["value"], changed["changed_by_name"]) == (800.0, "Dana Whitfield")
    assert (seed_change["value"], seed_change["changed_by_name"]) == (1000.0, None)
    assert changed["changed_at"] >= seed_change["changed_at"]


# --- The guard and the schema ---

SESSION_ROUTES = [
    (method, route.path)
    for route in router.routes
    if isinstance(route, APIRoute)
    for method in route.methods or ()
]


def test_the_walk_covers_the_page_reads():
    assert {
        ("GET", "/api/queue"),
        ("GET", "/api/runs/current"),
        ("GET", "/api/dispatches/latest"),
        ("GET", "/api/evaluations"),
        ("GET", "/api/evaluations/{run_id}"),
        ("GET", "/api/claims/{claim_id}"),
        ("GET", "/api/settings"),
    } <= set(SESSION_ROUTES)


@pytest.mark.parametrize(("method", "path"), SESSION_ROUTES)
def test_every_session_route_needs_a_session(browser, method, path):
    concrete = path.replace("{claim_id}", CLAIM).replace("{run_id}", "1")
    response = browser.request(method, concrete, json={})
    assert response.status_code == 401
    assert response.json()["detail"] == "Please sign in again."


def test_the_whole_apps_schema_keeps_the_rules(browser):
    assert rule_breaks(browser.get("/openapi.json").json()) == []
