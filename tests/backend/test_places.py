"""A claim's place, derived from its attempts, Decision and Payment."""

from sqlalchemy import insert

from backend.database import labeled_set_claims
from backend.enums import AttemptState, DecisionKind, LabeledSet, PaymentState, Place
from backend.places import place_of, queue
from tests.backend.builders import add_attempt, add_decision, add_payment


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
