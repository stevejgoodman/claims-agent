"""Starting a claim, the three reads, and working out a payout."""

import pytest
from sqlalchemy import insert, select, update

from backend import attempts as attempts_module
from backend.database import (
    attempts,
    calculations,
    decisions,
    now,
    payments,
    setting_changes,
)
from backend.enums import AttemptState, DecisionKind, PaymentState
from backend.settings import APPROVAL_LIMIT
from tests.backend.builders import run_of, start_body

SAME_CUSTOMER = ("CLM-1005", "CLM-1006")  # CUS-3005's two claims in the queue
WITH_EARLIER_CLAIMS = "CLM-1002"  # its customer has two seeded earlier claims


def hotel(amount: float, nights: int = 0) -> dict:
    return {
        "description": "Airport hotel",
        "amount": amount,
        "quantity": 1,
        "kind": "hotel" if nights else "expense",
        "nights": nights,
        "hours": 0,
    }


def payout_body(*lines: dict, benefit: str = "trip_delay", paid_by_others=0.0):
    return {"benefit": benefit, "lines": list(lines), "paid_by_others": paid_by_others}


# --- start_claim ---


def test_start_opens_attempt_one_and_resumes_it(client, queued, start):
    first = start(queued, "trace-1")
    assert first["number"] == 1
    assert first["state"] == AttemptState.UNCLOSED
    assert first["agent_version"] == "claim-agent@test"
    again = start(queued, "trace-2")
    assert again["attempt_id"] == first["attempt_id"]
    assert again["trace_id"] == "trace-2"


def test_start_refuses_a_set_b_claim(client, set_b_claim):
    response = client.post(
        f"/agent/claims/{set_b_claim}/start",
        json=start_body(),
    )
    assert response.status_code == 409
    assert "neither in the queue nor an evaluation copy" in response.json()["detail"]


def test_start_works_an_evaluation_copy_of_a_set_b_claim(
    seeded, set_b_claim, copy_of, start
):
    copy_id = copy_of(set_b_claim)
    attempt = start(copy_id, run_id=run_of(seeded, copy_id))
    assert attempt["number"] == 1
    assert attempt["run_id"] == run_of(seeded, copy_id)


def close_with_decision(seeded, claim_id: str, number: int = 1) -> int:
    """Record a decided attempt with a paid approval, straight into the tables."""
    with seeded.begin() as db:
        attempt_id = db.execute(
            insert(attempts)
            .values(
                claim_id=claim_id,
                number=number,
                state=AttemptState.DECIDED,
                agent_version="v",
                trace_id="t",
                started_at=now(),
            )
            .returning(attempts.c.id)
        ).scalar_one()
        db.execute(
            insert(decisions).values(
                claim_id=claim_id,
                attempt_id=attempt_id,
                decision=DecisionKind.APPROVE,
                payout=120.0,
                section="Policy wording, section 3",
                reason="Covered.",
                decided_by="claim-agent@test",
                decided_at=now(),
                manual_version="2026.2",
            )
        )
        db.execute(
            insert(payments).values(
                claim_id=claim_id, amount=120.0, state=PaymentState.PAID, paid_at=now()
            )
        )
    return attempt_id


def fail(seeded, claim_id: str, number: int):
    with seeded.begin() as db:
        db.execute(
            insert(attempts).values(
                claim_id=claim_id,
                number=number,
                state=AttemptState.FAILED,
                agent_version="v",
                trace_id="t",
                started_at=now(),
            )
        )


def test_start_refuses_a_decided_claim(client, seeded, queued):
    close_with_decision(seeded, queued)
    response = client.post(
        f"/agent/claims/{queued}/start",
        json=start_body(),
    )
    assert response.status_code == 409
    assert response.json()["detail"] == f"Claim {queued} has already been decided."


def test_start_refuses_a_claim_waiting_for_sign_off(client, seeded, queued):
    close_with_decision(seeded, queued)
    with seeded.begin() as db:
        db.execute(update(payments).values(state=PaymentState.HELD, paid_at=None))
    response = client.post(
        f"/agent/claims/{queued}/start",
        json=start_body(),
    )
    assert response.status_code == 409
    assert response.json()["detail"] == f"Claim {queued} has already been decided."


def test_a_start_racing_another_is_told_to_start_again(
    client, queued, start, monkeypatch
):
    start(queued)
    monkeypatch.setattr(attempts_module, "unclosed_attempt", lambda db, claim_id: None)
    response = client.post(
        f"/agent/claims/{queued}/start",
        json=start_body(),
    )
    assert response.status_code == 409
    assert response.json()["detail"] == f"Claim {queued} is already being started."


def test_start_opens_a_second_attempt_after_one_failure(seeded, queued, start):
    fail(seeded, queued, 1)
    assert start(queued)["number"] == 2


def test_start_refuses_a_claim_left_for_a_handler(client, seeded, queued):
    fail(seeded, queued, 1)
    fail(seeded, queued, 2)
    response = client.post(
        f"/agent/claims/{queued}/start",
        json=start_body(),
    )
    assert response.status_code == 409
    assert "left for a handler" in response.json()["detail"]


def test_start_on_an_unknown_claim_is_a_404(client):
    response = client.post(
        "/agent/claims/CLM-0000/start",
        json=start_body(),
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Claim CLM-0000 wasn't found."


# --- the reads ---


def test_reads_need_an_open_attempt(client, queued):
    for path in ("", "/policy", "/history"):
        response = client.get(f"/agent/claims/{queued}{path}")
        assert response.status_code == 409
        assert response.json()["detail"] == (
            f"Claim {queued} has no open attempt. "
            "It must be started before it can be worked."
        )


@pytest.mark.parametrize("path", ["", "/policy", "/history"])
def test_reads_on_an_unknown_claim_are_a_404(client, path):
    response = client.get(f"/agent/claims/CLM-0000{path}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Claim CLM-0000 wasn't found."


def test_payout_on_an_unknown_claim_is_a_404(client):
    response = client.post("/agent/claims/CLM-0000/payout", json=payout_body())
    assert response.status_code == 404


def test_get_claim_and_policy(client, queued, start):
    start(queued)
    claim = client.get(f"/agent/claims/{queued}").json()
    assert claim["claim_id"] == queued
    assert claim["story"]
    assert claim["decision"] is None
    assert claim["payment"] is None
    policy = client.get(f"/agent/claims/{queued}/policy").json()
    assert policy["policy_id"] == claim["policy_id"]
    assert policy["trip"]["trip_cost"] > 0


def test_history_holds_the_seeded_earlier_claims(client, start):
    start(WITH_EARLIER_CLAIMS)
    history = client.get(f"/agent/claims/{WITH_EARLIER_CLAIMS}/history").json()
    assert len(history) == 2
    assert [e["filed_on"] for e in history] == sorted(e["filed_on"] for e in history)


def test_history_adds_the_customers_other_decided_queue_claims(client, seeded, start):
    decided, current = SAME_CUSTOMER
    close_with_decision(seeded, decided)
    start(current)
    history = client.get(f"/agent/claims/{current}/history").json()
    assert history == [
        {
            "claim_id": decided,
            "filed_on": "2026-07-14",
            "incident_date": history[0]["incident_date"],
            "claim_type": history[0]["claim_type"],
            "summary": history[0]["summary"],
            "outcome": "approved",
            "amount_paid": 120.0,
        }
    ]


def test_history_of_a_copy_has_only_the_seeded_earlier_claims(
    client, seeded, copy_of, start
):
    decided, current = SAME_CUSTOMER
    close_with_decision(seeded, decided)
    copy_id = copy_of(current)
    start(copy_id, run_id=run_of(seeded, copy_id))
    assert client.get(f"/agent/claims/{copy_id}/history").json() == []


# --- calculate_payout ---


def test_payout_works_out_and_keeps_the_calculation(client, seeded, queued, start):
    attempt = start(queued)
    response = client.post(
        f"/agent/claims/{queued}/payout", json=payout_body(hotel(245.0), hotel(95.0))
    )
    assert response.status_code == 200
    assert response.json() == {
        "lines": [
            {"description": "Airport hotel", "amount": 245.0},
            {"description": "Airport hotel", "amount": 95.0},
        ],
        "total": 340.0,
        "needs_sign_off": False,
    }
    with seeded.connect() as db:
        kept = db.execute(select(calculations)).mappings().all()
    assert [(c["attempt_id"], c["total"]) for c in kept] == [
        (attempt["attempt_id"], 340.0)
    ]


def test_payout_applies_the_plans_limits(client, start):
    # CLM-1001 is on Premium with one traveler: a hotel night is capped at $350
    start("CLM-1001")
    response = client.post(
        "/agent/claims/CLM-1001/payout",
        json=payout_body(hotel(900.0, nights=2), paid_by_others=100.0),
    )
    assert response.json()["lines"] == [
        {"description": "Airport hotel, limited to $700.00", "amount": 700.0},
        {"description": "Less what others have paid or refunded", "amount": -100.0},
    ]
    assert response.json()["total"] == 600.0


def test_needs_sign_off_follows_the_approval_limit_setting(
    client, seeded, queued, start
):
    start(queued)
    body = payout_body(hotel(500.0))
    assert (
        client.post(f"/agent/claims/{queued}/payout", json=body).json()[
            "needs_sign_off"
        ]
        is False
    )
    with seeded.begin() as db:
        db.execute(
            insert(setting_changes).values(
                name=APPROVAL_LIMIT, value=400.0, changed_by="HND-01", changed_at=now()
            )
        )
    assert (
        client.post(f"/agent/claims/{queued}/payout", json=body).json()[
            "needs_sign_off"
        ]
        is True
    )


def test_payout_needs_every_input(client, queued, start):
    start(queued)
    line = hotel(100.0)
    del line["nights"]
    response = client.post(
        f"/agent/claims/{queued}/payout",
        json={"benefit": "trip_delay", "lines": [line], "paid_by_others": 0},
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "lines.0.nights is required."
    missing = client.post(
        f"/agent/claims/{queued}/payout",
        json={"benefit": "trip_delay", "lines": [hotel(100.0)]},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == "paid_by_others is required."


def test_payout_needs_an_open_attempt(client, queued):
    response = client.post(f"/agent/claims/{queued}/payout", json=payout_body())
    assert response.status_code == 409
