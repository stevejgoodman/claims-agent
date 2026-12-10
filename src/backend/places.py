"""Where each claim stands: derived from attempts, Decision and Payment, never stored.

The first rule that matches wins: a held Payment is waiting for sign-off; an
unclosed attempt is in progress; a Decision, referrals included, is decided; two
failed attempts leave it for a handler; one failed attempt is in progress; no
attempts is waiting. A claim has at most one unclosed attempt, and a new one starts
only when none is unclosed, so an unclosed attempt is always the latest.
"""

from sqlalchemy import Connection, Select, and_, case, exists, func, select

from backend.database import attempts, claims, decisions, labeled_set_claims, payments
from backend.enums import AttemptState, LabeledSet, PaymentState, Place

FAILURES_LEFT_FOR_A_HANDLER = 2
# The places a dispatch takes claims from, and so leaves for the next one
DISPATCHABLE = (Place.WAITING, Place.IN_PROGRESS)

_held = exists().where(
    payments.c.claim_id == claims.c.claim_id, payments.c.state == PaymentState.HELD
)
_unclosed = exists().where(
    attempts.c.claim_id == claims.c.claim_id,
    attempts.c.state == AttemptState.UNCLOSED,
)
_decided = exists().where(decisions.c.claim_id == claims.c.claim_id)
_failures = (
    select(func.count())
    .where(
        attempts.c.claim_id == claims.c.claim_id,
        attempts.c.state == AttemptState.FAILED,
    )
    .scalar_subquery()
)

place = case(
    (_held, Place.WAITING_FOR_SIGN_OFF.value),
    (_unclosed, Place.IN_PROGRESS.value),
    (_decided, Place.DECIDED.value),
    (_failures >= FAILURES_LEFT_FOR_A_HANDLER, Place.LEFT_FOR_HANDLER.value),
    (_failures == 1, Place.IN_PROGRESS.value),
    else_=Place.WAITING.value,
).label("place")


# A claim is in the queue when it is one of set A's, never an evaluation copy
in_queue = and_(
    exists().where(
        labeled_set_claims.c.claim_id == claims.c.claim_id,
        labeled_set_claims.c.labeled_set == LabeledSet.A,
    ),
    claims.c.source_claim_id.is_(None),
)


def queue() -> Select:
    """The queue's claims, oldest submitted first, with their places."""
    return (
        select(claims.c.claim_id, claims.c.submitted_on, place)
        .where(in_queue)
        .order_by(claims.c.submitted_on, claims.c.claim_id)
    )


# A claim's Decision, joined beside its place. An alias, so the place's own look at
# decisions isn't correlated with it
decision_beside = decisions.alias("decision")


def place_of(db: Connection, claim_id: str) -> Place:
    """Return where one claim stands."""
    query = select(place).where(claims.c.claim_id == claim_id)
    return Place(db.execute(query).scalar_one())
