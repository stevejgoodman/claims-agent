"""What a finished run leaves: a dispatch's summary, and an evaluation's scores
against the handlers' decisions, computed as Phase 1 did."""

import csv
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from backend.api_models import RunClaim
from backend.database import ROOT, expected_decisions, now, payments, runs
from backend.enums import (
    AttemptState,
    DecisionKind,
    LabeledSet,
    PaymentState,
    Place,
    RunStatus,
)
from backend.run_reads import run_claims_of, run_row
from backend.scores import scored
from evals.scoring import is_right, mistake_cost
from tests.backend.builders import add_attempt, add_decision, add_payment, add_run

PHASE_1_RESULTS = ROOT / "data/evals/results/set_b"


def finish(client, run_id: int) -> dict:
    response = client.post(f"/agent/runs/{run_id}/finish")
    assert response.status_code == 200, response.text
    return response.json()


def decide(db, claim_id, kind, run_id, payout=0.0) -> None:
    attempt = add_attempt(db, claim_id, 1, AttemptState.DECIDED, run_id=run_id)
    add_decision(db, claim_id, attempt, kind, payout=payout)


# --- A dispatch's summary ---


def test_a_finished_dispatch_stores_its_summary(client, seeded):
    paid, held, declined, referred, left, unclosed, waiting = [
        f"CLM-10{n:02d}" for n in range(1, 8)
    ]
    claim_ids = (paid, held, declined, referred, left, unclosed, waiting)
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=claim_ids)
        decide(db, paid, DecisionKind.APPROVE, run_id, 400.0)
        add_payment(db, paid, PaymentState.PAID, amount=400.0)
        decide(db, held, DecisionKind.APPROVE, run_id, 1500.0)
        add_payment(db, held, PaymentState.HELD, amount=1500.0)
        decide(db, declined, DecisionKind.DECLINE, run_id)
        decide(db, referred, DecisionKind.REFER, run_id)
        add_attempt(db, left, 1, AttemptState.FAILED, run_id=run_id)
        add_attempt(db, left, 2, AttemptState.FAILED, run_id=run_id)
        add_attempt(db, unclosed, 1, AttemptState.UNCLOSED, run_id=run_id)
    run = finish(client, run_id)
    assert run["measures"] is None
    assert run["summary"] == {
        "approved": 2,
        "declined": 1,
        "referred": 1,
        "waiting_for_sign_off": [{"claim_id": held, "payout": 1500.0}],
        "left_for_handler": [left],
        "for_next_dispatch": [unclosed, waiting],
    }


def test_a_later_sign_off_doesnt_rewrite_the_summary(client, seeded):
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=("CLM-1001",))
        decide(db, "CLM-1001", DecisionKind.APPROVE, run_id, 1500.0)
        add_payment(db, "CLM-1001", PaymentState.HELD, amount=1500.0)
    finish(client, run_id)
    with seeded.begin() as db:
        db.execute(update(payments).values(state=PaymentState.PAID))
        stored = db.execute(select(runs.c.summary)).scalar_one()
    assert stored["waiting_for_sign_off"] == [
        {"claim_id": "CLM-1001", "payout": 1500.0}
    ]


# --- An evaluation's scores ---


def handler_approvals(seeded, count: int) -> list[dict]:
    """Set B claims the handlers approved with a payout of more than $5."""
    query = (
        select(expected_decisions)
        .where(
            expected_decisions.c.labeled_set == LabeledSet.B,
            expected_decisions.c.decision == DecisionKind.APPROVE,
            expected_decisions.c.payout > 5,
        )
        .order_by(expected_decisions.c.claim_id)
        .limit(count)
    )
    with seeded.connect() as db:
        return [dict(row) for row in db.execute(query).mappings()]


def test_an_evaluation_is_scored_as_phase_1_scored(client, seeded, copy_of):
    close, off, held, undecided = handler_approvals(seeded, 4)
    copies = [copy_of(row["claim_id"]) for row in (close, off, held, undecided)]
    started = now() - timedelta(seconds=100)
    with seeded.begin() as db:
        run_id = db.execute(select(runs.c.run_id)).scalar_one()
        db.execute(update(runs).values(started_at=started))
        answers = [
            (close["payout"] + 0.5, None),
            (off["payout"] + 2, None),
            (held["payout"], PaymentState.HELD),
        ]
        for copy_id, (payout, payment) in zip(copies, answers, strict=False):
            attempt = add_attempt(
                db,
                copy_id,
                1,
                AttemptState.DECIDED,
                run_id=run_id,
                cost=0.01,
                started_at=started + timedelta(seconds=10),
                ended_at=started + timedelta(seconds=40),
            )
            add_decision(db, copy_id, attempt, DecisionKind.APPROVE, payout=payout)
            if payment:
                add_payment(db, copy_id, payment, amount=payout)
        add_attempt(
            db,
            copies[3],
            1,
            AttemptState.UNCLOSED,
            run_id=run_id,
            cost=0.03,
            started_at=started + timedelta(seconds=50),
        )
    measures = finish(client, run_id)["measures"]

    phase_1 = [
        ({"decision": "approve", "payout": close["payout"] + 0.5}, close),
        ({"decision": "approve", "payout": off["payout"] + 2}, off),
        ({"decision": "approve", "payout": held["payout"]}, held),
        ({"decision": "refer", "payout": 0.0}, undecided),
    ]
    rights = [is_right(answer, expected) for answer, expected in phase_1]
    assert rights == [True, False, True, False]
    costs = [mistake_cost(answer, expected) for answer, expected in phase_1]
    assert measures["accuracy"] == 0.5
    assert measures["decision_accuracy"] == 0.75
    assert measures["straight_through"] == 0.75
    assert measures["cost_of_mistakes"] == pytest.approx(sum(costs))
    assert measures["model_cost_per_claim"] == pytest.approx(0.06 / 4)
    # Three 30 s attempts, and one from 50 s in to the run's end at about 100 s
    assert measures["seconds_per_claim"] == pytest.approx((90 + 50) / 4, abs=2)
    assert measures["run_seconds"] == pytest.approx(100, abs=2)


def test_a_copy_is_scored_against_its_originals_handler_decision(
    client, seeded, copy_of
):
    (approval,) = handler_approvals(seeded, 1)
    copy_id = copy_of(approval["claim_id"])
    with seeded.begin() as db:
        run = run_row(db, db.execute(select(runs.c.run_id)).scalar_one())
        decide(db, copy_id, DecisionKind.DECLINE, run["run_id"])
        (claim,) = run_claims_of(db, run)
    result = scored(claim, approval)
    assert result.source_claim_id == approval["claim_id"]
    assert result.handler_decision == DecisionKind.APPROVE
    assert not result.right
    assert result.mistake_cost == 1500


def phase_1_rows() -> list[dict]:
    with Path(PHASE_1_RESULTS / "no_memory_no_payout_run1.csv").open() as results:
        return list(csv.DictReader(results))


@pytest.mark.parametrize("row", phase_1_rows(), ids=lambda row: row["claim_id"])
def test_the_app_scores_phase_1s_results_as_phase_1_did(row):
    claim = RunClaim(
        claim_id=row["claim_id"],
        source_claim_id=None,
        place=Place.DECIDED,
        decision=row["agent"],
        payout=float(row["agent_payout"]),
        cost=0.0,
        seconds=0.0,
    )
    expected = {"decision": row["handler"], "payout": float(row["handler_payout"])}
    result = scored(claim, expected)
    assert result.right == (row["right"] == "True")
    assert result.mistake_cost == pytest.approx(float(row["mistake_cost"]), abs=0.005)


# --- Cost and time in a run ---


def test_time_counts_only_inside_the_run_and_cost_goes_with_its_run(seeded):
    start = now() - timedelta(seconds=300)
    with seeded.begin() as db:
        earlier = add_run(db, status=RunStatus.STOPPED, claim_ids=("CLM-1001",))
        run_id = add_run(
            db,
            claim_ids=("CLM-1001",),
            started_at=start,
            ended_at=start + timedelta(seconds=60),
        )
        # Began 100 s before the run and outlasted it: 60 s count
        add_attempt(
            db,
            "CLM-1001",
            1,
            AttemptState.FAILED,
            run_id=run_id,
            cost=0.02,
            started_at=start - timedelta(seconds=100),
            ended_at=start + timedelta(seconds=200),
        )
        # Another run's attempt counts nowhere here
        add_attempt(db, "CLM-1001", 2, AttemptState.FAILED, run_id=earlier, cost=5.0)
        (claim,) = run_claims_of(db, run_row(db, run_id))
    assert claim.cost == pytest.approx(0.02)
    assert claim.seconds == pytest.approx(60)
