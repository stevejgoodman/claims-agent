"""A claim's place, derived from its attempts, Decision and Payment."""

from sqlalchemy import Connection, insert

from backend.database import attempts, decisions, labeled_set_claims, now, payments
from backend.enums import AttemptState, DecisionKind, LabeledSet, PaymentState, Place
from backend.places import place_of, queue


def add_attempt(db: Connection, claim_id: str, number: int, state: AttemptState) -> int:
    """Add an attempt on a claim and return its id."""
    return db.execute(
        insert(attempts)
        .values(
            claim_id=claim_id,
            number=number,
            state=state,
            agent_version="v1",
            trace_id="t",
            started_at=now(),
        )
        .returning(attempts.c.id)
    ).scalar_one()


def add_decision(db: Connection, claim_id: str, attempt_id: int, kind: DecisionKind):
    """Record a Decision on a claim, straight into the table."""
    db.execute(
        insert(decisions).values(
            claim_id=claim_id,
            attempt_id=attempt_id,
            decision=kind,
            payout=0.0,
            section="Policy wording, section 5",
            reason="A reason.",
            decided_by="test",
            decided_at=now(),
            manual_version="2026.2",
        )
    )


def add_payment(db: Connection, claim_id: str, state: PaymentState):
    """Add a Payment on a claim, straight into the table."""
    db.execute(insert(payments).values(claim_id=claim_id, amount=1500.0, state=state))


def test_a_claim_with_no_attempts_is_waiting(db, add_claim):
    assert place_of(db, add_claim()) == Place.WAITING


def test_one_failed_attempt_is_still_in_progress(db, add_claim):
    claim_id = add_claim()
    add_attempt(db, claim_id, 1, AttemptState.FAILED)
    assert place_of(db, claim_id) == Place.IN_PROGRESS


def test_two_failed_attempts_leave_it_for_a_handler(db, add_claim):
    claim_id = add_claim()
    add_attempt(db, claim_id, 1, AttemptState.FAILED)
    add_attempt(db, claim_id, 2, AttemptState.FAILED)
    assert place_of(db, claim_id) == Place.LEFT_FOR_HANDLER


def test_a_referral_is_decided_and_outranks_failures(db, add_claim):
    claim_id = add_claim()
    add_attempt(db, claim_id, 1, AttemptState.FAILED)
    add_attempt(db, claim_id, 2, AttemptState.FAILED)
    attempt_id = add_attempt(db, claim_id, 3, AttemptState.DECIDED)
    add_decision(db, claim_id, attempt_id, DecisionKind.REFER)
    assert place_of(db, claim_id) == Place.DECIDED


def test_an_unclosed_attempt_is_in_progress_even_with_a_decision(db, add_claim):
    claim_id = add_claim()
    attempt_id = add_attempt(db, claim_id, 1, AttemptState.UNCLOSED)
    add_decision(db, claim_id, attempt_id, DecisionKind.APPROVE)
    add_payment(db, claim_id, PaymentState.PENDING)
    assert place_of(db, claim_id) == Place.IN_PROGRESS


def test_an_unclosed_attempt_outranks_two_failures(db, add_claim):
    claim_id = add_claim()
    add_attempt(db, claim_id, 1, AttemptState.FAILED)
    add_attempt(db, claim_id, 2, AttemptState.FAILED)
    add_attempt(db, claim_id, 3, AttemptState.UNCLOSED)
    assert place_of(db, claim_id) == Place.IN_PROGRESS


def test_a_held_payment_is_waiting_for_sign_off_above_everything(db, add_claim):
    claim_id = add_claim()
    attempt_id = add_attempt(db, claim_id, 1, AttemptState.DECIDED)
    add_decision(db, claim_id, attempt_id, DecisionKind.APPROVE)
    add_payment(db, claim_id, PaymentState.HELD)
    add_attempt(db, claim_id, 2, AttemptState.UNCLOSED)
    assert place_of(db, claim_id) == Place.WAITING_FOR_SIGN_OFF


def test_a_paid_approval_is_decided(db, add_claim):
    claim_id = add_claim()
    attempt_id = add_attempt(db, claim_id, 1, AttemptState.DECIDED)
    add_decision(db, claim_id, attempt_id, DecisionKind.APPROVE)
    add_payment(db, claim_id, PaymentState.PAID)
    assert place_of(db, claim_id) == Place.DECIDED


def test_the_queue_has_set_as_claims_with_each_ones_own_place(db, add_claim):
    waiting, failed, copy = add_claim("CLM-0001"), add_claim("CLM-0002"), "CLM-0003"
    add_claim(copy, source_claim_id=waiting)
    set_b = add_claim("CLM-0004")
    db.execute(
        insert(labeled_set_claims),
        [
            {"labeled_set": LabeledSet.A, "claim_id": claim_id, "tiny": False}
            for claim_id in (waiting, failed, copy)
        ]
        + [{"labeled_set": LabeledSet.B, "claim_id": set_b, "tiny": False}],
    )
    add_attempt(db, failed, 1, AttemptState.FAILED)
    add_attempt(db, failed, 2, AttemptState.FAILED)
    rows = db.execute(queue()).all()
    assert [(row.claim_id, row.place) for row in rows] == [
        (waiting, Place.WAITING),
        (failed, Place.LEFT_FOR_HANDLER),
    ]
