"""Recording a Decision on a claim, and paying an approved claim's Payment.

A Decision and a Payment are each unique per claim. An approval's Payment starts
pending; paying it makes it paid at or under the approval limit, or holds it over
the limit for a handler's sign-off, which pays it. Each state change is a
conditional update, so no retry, restart or race can pay twice. The app closes the
attempt itself: on a decline or referral when it is recorded, and on an approval
when its Payment is paid or held.
"""

from sqlalchemy import Connection, exists, insert, select, update
from sqlalchemy.exc import IntegrityError

from backend import attempts
from backend.attempts import ALREADY_DECIDED
from backend.calculations import latest_calculation
from backend.context_files import manual_version
from backend.database import decisions, now, payments
from backend.enums import AttemptState, DecisionKind, PaymentState
from backend.errors import conflict, falls_short
from backend.models import DecisionRequest, Payment
from backend.money import dollars
from backend.reads import find_claim, payment_row
from backend.records import check_calculation, check_request
from backend.settings import approval_limit

NOTHING_TO_PAY = "Claim {claim_id} has no approved payout to pay."
COPY_NOT_SIGNED_OFF = "{claim_id} is an evaluation copy; nobody signs it off."
NOTHING_TO_SIGN_OFF = "Claim {claim_id} has no payment waiting for sign-off."
WRONG_AMOUNT = "Claim {claim_id}'s payment is {expected}, not {given}."
PAID = "Paid {amount}."
HELD = "Held for sign-off: {amount} is over the {limit} approval limit."
ALREADY = "Already {state}; nothing more was paid."


def refuse_if_decided(db: Connection, claim_id: str) -> None:
    """Raise a 409 when the claim already has a Decision."""
    decided = select(exists().where(decisions.c.claim_id == claim_id))
    if db.execute(decided).scalar_one():
        raise conflict(ALREADY_DECIDED.format(claim_id=claim_id))


def insert_decision(db: Connection, values: dict) -> None:
    """Insert a Decision, or raise a 409 when another just took its place."""
    try:
        with db.begin_nested():
            db.execute(insert(decisions).values(values))
    except IntegrityError as error:
        claim_id = values["claim_id"]
        raise conflict(ALREADY_DECIDED.format(claim_id=claim_id)) from error


def record(db: Connection, claim_id: str, request: DecisionRequest) -> None:
    """Record a Decision meeting section 14, with a pending Payment for an approval."""
    claim = find_claim(db, claim_id)
    refuse_if_decided(db, claim_id)
    attempt = attempts.open_attempt(db, claim)
    check_request(request)
    approval = request.decision == DecisionKind.APPROVE
    calculation = (
        check_calculation(request.payout, latest_calculation(db, attempt["id"]))
        if approval
        else None
    )
    insert_decision(
        db,
        {
            "claim_id": claim_id,
            "attempt_id": attempt["id"],
            "decision": request.decision,
            "payout": request.payout,
            "calculation_id": calculation["id"] if calculation else None,
            "section": request.section,
            "reason": request.reason,
            "decided_by": request.decided_by,
            "decided_at": now(),
            "manual_version": manual_version(),
        },
    )
    if approval:
        open_payment(db, claim_id, request.payout)
    else:
        attempts.close(db, attempt["id"], AttemptState.DECIDED, None)


def open_payment(db: Connection, claim_id: str, amount: float) -> None:
    """Create an approved claim's one Payment, pending until it is paid or held."""
    db.execute(
        insert(payments).values(
            claim_id=claim_id, amount=amount, state=PaymentState.PENDING
        )
    )


def settle(db: Connection, claim_id: str, state: PaymentState) -> bool:
    """Move a pending Payment to paid or held; return whether this call moved it."""
    paid_at = now() if state == PaymentState.PAID else None
    statement = (
        update(payments)
        .where(
            payments.c.claim_id == claim_id, payments.c.state == PaymentState.PENDING
        )
        .values(state=state, paid_at=paid_at)
    )
    return db.execute(statement).rowcount == 1


def pay(db: Connection, claim_id: str, amount: float) -> str:
    """Pay an approved claim's Payment, or hold it over the limit; say what happened.

    A Payment already paid or held is answered with its state and paid nothing
    more, even once its attempt has closed.
    """
    claim = find_claim(db, claim_id)
    payment = payment_row(db, claim_id)
    if payment is None:
        raise conflict(NOTHING_TO_PAY.format(claim_id=claim_id))
    if payment["state"] != PaymentState.PENDING:
        return ALREADY.format(state=payment["state"])
    attempt = attempts.open_attempt(db, claim)
    if amount != payment["amount"]:
        expected, given = dollars(payment["amount"]), dollars(amount)
        refusal = WRONG_AMOUNT.format(claim_id=claim_id, expected=expected, given=given)
        raise falls_short(refusal)
    limit = approval_limit(db)
    state = PaymentState.PAID if payment["amount"] <= limit else PaymentState.HELD
    if not settle(db, claim_id, state):
        settled = payment_row(db, claim_id) or payment
        return ALREADY.format(state=settled["state"])
    attempts.close(db, attempt["id"], AttemptState.DECIDED, None)
    if state == PaymentState.HELD:
        return HELD.format(amount=dollars(payment["amount"]), limit=dollars(limit))
    return PAID.format(amount=dollars(payment["amount"]))


def sign_off(db: Connection, claim_id: str, handler_id: str) -> Payment:
    """Sign off a held Payment, which pays it at once, recording who and when;
    return the Payment.

    An evaluation copy is never signed off, and a Payment that isn't held gets a 409.
    """
    claim = find_claim(db, claim_id)
    if claim["source_claim_id"] is not None:
        raise conflict(COPY_NOT_SIGNED_OFF.format(claim_id=claim_id))
    moment = now()
    signed = db.execute(
        update(payments)
        .where(payments.c.claim_id == claim_id, payments.c.state == PaymentState.HELD)
        .values(
            state=PaymentState.PAID,
            signed_off_by=handler_id,
            signed_off_at=moment,
            paid_at=moment,
        )
        .returning(*payments.c)
    )
    payment = signed.mappings().first()
    if payment is None:
        raise conflict(NOTHING_TO_SIGN_OFF.format(claim_id=claim_id))
    return Payment.model_validate(payment)
