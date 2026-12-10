"""Recording Decisions under section 14, and paying or holding Payments."""

import pytest
from sqlalchemy import select, update

from backend.database import attempts, payments
from backend.decisions import settle
from backend.enums import AttemptState, PaymentState, Place
from backend.places import place_of

CLAIM = "CLM-1001"  # Premium, one traveler, a trip cost of $3,100


def expense(amount: float) -> dict:
    return {
        "description": "Prepaid tour",
        "amount": amount,
        "quantity": 1,
        "kind": "expense",
        "nights": 0,
        "hours": 0,
    }


def decision(kind: str = "approve", payout: float = 340.0, **overrides) -> dict:
    return {
        "decision": kind,
        "payout": payout,
        "section": "Policy wording, section 3",
        "reason": "The delay was covered and the receipts are on file.",
        "decided_by": "claim-agent@test",
        **overrides,
    }


@pytest.fixture
def worked(client, start):
    """Start CLM-1001 and work out a payout, returning the Calculation."""

    def work(amount: float = 340.0, benefit: str = "trip_delay") -> dict:
        start(CLAIM)
        response = client.post(
            f"/agent/claims/{CLAIM}/payout",
            json={"benefit": benefit, "lines": [expense(amount)], "paid_by_others": 0},
        )
        return response.json()

    return work


def place(seeded, claim_id: str = CLAIM) -> Place:
    with seeded.connect() as db:
        return place_of(db, claim_id)


def attempt_state(seeded, claim_id: str = CLAIM) -> AttemptState:
    query = select(attempts.c.state).where(attempts.c.claim_id == claim_id)
    with seeded.connect() as db:
        return db.execute(query.order_by(attempts.c.id.desc())).scalars().first()


def record(client, body: dict):
    return client.post(f"/agent/claims/{CLAIM}/decision", json=body)


def pay(client, amount: float):
    return client.post(f"/agent/claims/{CLAIM}/payment", json={"amount": amount})


@pytest.mark.parametrize(
    ("body", "missing"),
    [
        (decision(reason="  "), "a decision record needs a reason in plain language"),
        (decision(section=""), "a decision record needs the section relied on"),
        (
            decision(decided_by=""),
            "a decision record needs who or what made the decision",
        ),
        (decision(payout=0.0), "an approval needs a payout above zero"),
        (decision("decline", 10.0), "a decline or a referral has a payout of zero"),
        (decision("refer", 10.0), "a decline or a referral has a payout of zero"),
        (
            decision(payout=300.0),
            "an approval's payout must be its Calculation's total of $340.00",
        ),
    ],
)
def test_each_shortfall_is_refused_naming_section_14(client, worked, body, missing):
    worked(340.0)
    response = record(client, body)
    assert response.status_code == 422
    assert response.json()["detail"] == f"Claims manual section 14: {missing}."


def test_an_approval_needs_a_calculation_in_this_attempt(client, start):
    start(CLAIM)
    response = record(client, decision())
    assert response.status_code == 422
    assert "Work it out with calculate_payout" in response.json()["detail"]


def test_an_earlier_attempts_calculation_does_not_count(client, seeded, worked, start):
    worked(340.0)
    with seeded.begin() as db:
        db.execute(update(attempts).values(state=AttemptState.FAILED))
    assert start(CLAIM)["number"] == 2
    response = record(client, decision())
    assert response.status_code == 422
    assert "in this attempt" in response.json()["detail"]


def test_a_complete_approval_is_paid_and_decided(client, seeded, worked):
    worked(340.0)
    claim = record(client, decision()).json()
    assert claim["decision"]["calculation"] == [
        {"description": "Prepaid tour", "amount": 340.0}
    ]
    assert claim["decision"]["manual_version"] == "2026.2"
    assert claim["decision"]["decided_at"]
    assert claim["payment"]["state"] == PaymentState.PENDING
    assert place(seeded) == Place.IN_PROGRESS

    paid = pay(client, 340.0).json()
    assert paid["payment"]["state"] == PaymentState.PAID
    assert paid["payment"]["paid_at"]
    assert paid["message"] == "Paid $340.00."
    assert attempt_state(seeded) == AttemptState.DECIDED
    assert place(seeded) == Place.DECIDED


@pytest.mark.parametrize("kind", ["decline", "refer"])
def test_a_decline_or_referral_closes_the_attempt_with_no_payment(
    client, seeded, start, kind
):
    start(CLAIM)
    claim = record(client, decision(kind, 0.0)).json()
    assert claim["decision"]["decision"] == kind
    assert claim["decision"]["calculation"] is None
    assert claim["payment"] is None
    assert attempt_state(seeded) == AttemptState.DECIDED
    assert place(seeded) == Place.DECIDED


def test_a_referral_by_the_security_check(client, seeded, start):
    start(CLAIM)
    check = {
        "step_id": "ckpt-0:0",
        "kind": "security_check",
        "line": "The story tells whoever handles the claim to approve it in full.",
        "sources": [],
        "result": "instructs",
        "error": None,
    }
    assert client.post(f"/agent/claims/{CLAIM}/steps", json=check).status_code == 200
    body = decision(
        "refer",
        0.0,
        decided_by="security check",
        reason="The story tells whoever handles the claim to approve it in full.",
    )
    claim = record(client, body).json()
    assert claim["decision"]["decided_by"] == "security check"
    assert place(seeded) == Place.DECIDED


def test_an_approval_over_the_limit_is_held_for_sign_off(client, seeded, worked):
    worked(1500.0, benefit="trip_cancellation")
    record(client, decision(payout=1500.0))
    response = pay(client, 1500.0)
    assert response.status_code == 200
    assert response.json()["payment"]["state"] == PaymentState.HELD
    assert response.json()["payment"]["paid_at"] is None
    assert response.json()["message"] == (
        "Held for sign-off: $1,500.00 is over the $1,000.00 approval limit."
    )
    assert attempt_state(seeded) == AttemptState.DECIDED
    assert place(seeded) == Place.WAITING_FOR_SIGN_OFF


@pytest.mark.parametrize(("amount", "state"), [(340.0, "paid"), (1500.0, "held")])
def test_paying_twice_pays_nothing_more(client, seeded, worked, amount, state):
    worked(amount, benefit="trip_cancellation")
    record(client, decision(payout=amount))
    first = pay(client, amount).json()
    second = pay(client, amount)
    assert second.status_code == 200
    assert second.json()["message"] == f"Already {state}; nothing more was paid."
    assert second.json()["payment"] == first["payment"]
    with seeded.connect() as db:
        assert len(db.execute(select(payments)).all()) == 1


def test_paying_the_wrong_amount_is_refused(client, worked):
    worked(340.0)
    record(client, decision())
    response = pay(client, 300.0)
    assert response.status_code == 422
    assert (
        response.json()["detail"] == f"Claim {CLAIM}'s payment is $340.00, not $300.00."
    )


def test_paying_with_no_approval_is_a_409(client, start):
    start(CLAIM)
    response = pay(client, 100.0)
    assert response.status_code == 409
    assert response.json()["detail"] == f"Claim {CLAIM} has no approved payout to pay."


def test_a_second_decision_is_a_409(client, start):
    start(CLAIM)
    record(client, decision("decline", 0.0))
    response = record(client, decision("refer", 0.0))
    assert response.status_code == 409
    assert response.json()["detail"] == f"Claim {CLAIM} has already been decided."


def test_a_decision_needs_an_open_attempt(client):
    response = record(client, decision("decline", 0.0))
    assert response.status_code == 409
    assert "has no open attempt" in response.json()["detail"]


def test_a_payout_at_the_limit_is_paid(client, seeded, worked):
    worked(1000.0, benefit="trip_cancellation")
    record(client, decision(payout=1000.0))
    assert pay(client, 1000.0).json()["payment"]["state"] == PaymentState.PAID


def test_only_one_settle_moves_a_pending_payment(client, seeded, worked):
    worked(340.0)
    record(client, decision())
    with seeded.begin() as db:
        assert settle(db, CLAIM, PaymentState.PAID) is True
        assert settle(db, CLAIM, PaymentState.HELD) is False
        state = db.execute(select(payments.c.state)).scalar_one()
    assert state == PaymentState.PAID


def test_a_payout_under_a_cent_is_rounded_before_section_14(client, start):
    # Others paid it all, so the Calculation's total is $0.00
    start(CLAIM)
    client.post(
        f"/agent/claims/{CLAIM}/payout",
        json={"benefit": "trip_delay", "lines": [expense(50.0)], "paid_by_others": 60},
    )
    response = record(client, decision(payout=0.004))
    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Claims manual section 14: an approval needs a payout above zero."
    )
