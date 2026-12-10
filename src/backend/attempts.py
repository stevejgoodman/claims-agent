"""Attempts: starting or resuming one on a claim, finding the open one, closing it,
and adding a model call to its totals.

Each change to an attempt is a conditional update on its state being unclosed, so a
retry or a race can't close it twice.
"""

from sqlalchemy import Connection, RowMapping, exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from backend.database import attempts, claims, labeled_set_claims, now
from backend.enums import AttemptState, LabeledSet, Place
from backend.errors import conflict
from backend.models import Attempt, ModelCallRequest, StartRequest
from backend.places import place_of
from backend.reads import find_claim

ALREADY_DECIDED = "Claim {claim_id} has already been decided."
CANT_START = {
    Place.DECIDED: ALREADY_DECIDED,
    Place.WAITING_FOR_SIGN_OFF: ALREADY_DECIDED,
    Place.LEFT_FOR_HANDLER: (
        "Claim {claim_id} has failed twice and is left for a handler."
    ),
}
NOT_WORKABLE = (
    "Claim {claim_id} is neither in the queue nor an evaluation copy, so it can't "
    "be worked."
)
NO_OPEN_ATTEMPT = (
    "Claim {claim_id} has no open attempt. It must be started before it can be worked."
)
ALREADY_STARTING = "Claim {claim_id} is already being started."


def unclosed_attempt(db: Connection, claim_id: str) -> RowMapping | None:
    """Return a claim's unclosed attempt, if it has one."""
    query = select(attempts).where(
        attempts.c.claim_id == claim_id, attempts.c.state == AttemptState.UNCLOSED
    )
    return db.execute(query).mappings().first()


def latest_attempt(
    db: Connection, claim_id: str, lock: bool = False
) -> RowMapping | None:
    """Return the claim's most recent attempt, if any, locked for update if asked."""
    query = (
        select(attempts)
        .where(attempts.c.claim_id == claim_id)
        .order_by(attempts.c.number.desc())
        .limit(1)
    )
    if lock:
        query = query.with_for_update()
    return db.execute(query).mappings().first()


def open_attempt(db: Connection, claim: RowMapping) -> RowMapping:
    """Return the attempt open on a claim, or raise a 409."""
    attempt = unclosed_attempt(db, claim["claim_id"])
    if attempt is None:
        raise conflict(NO_OPEN_ATTEMPT.format(claim_id=claim["claim_id"]))
    return attempt


def is_workable(db: Connection, claim_id: str) -> bool:
    """Whether a claim is in the queue or is an evaluation copy."""
    in_set_a = exists().where(
        labeled_set_claims.c.claim_id == claims.c.claim_id,
        labeled_set_claims.c.labeled_set == LabeledSet.A,
    )
    query = select(
        exists().where(
            claims.c.claim_id == claim_id,
            or_(claims.c.source_claim_id.is_not(None), in_set_a),
        )
    )
    return db.execute(query).scalar_one()


def attempt_row(db: Connection, attempt_id: int) -> RowMapping:
    """Return one attempt's row."""
    query = select(attempts).where(attempts.c.id == attempt_id)
    return db.execute(query).mappings().one()


def resume(db: Connection, attempt: RowMapping, trace_id: str) -> RowMapping:
    """Carry on an unclosed attempt, under the harness's new trace."""
    db.execute(
        update(attempts).where(attempts.c.id == attempt["id"]).values(trace_id=trace_id)
    )
    return attempt_row(db, attempt["id"])


def open_new(db: Connection, claim_id: str, request: StartRequest) -> RowMapping:
    """Open the claim's next attempt, or raise a 409 when another just opened.

    Two starts racing on a claim open one attempt: the other is told it's already
    being started, and the harness starts again to resume that attempt.
    """
    count = select(func.count()).where(attempts.c.claim_id == claim_id)
    number = db.execute(count).scalar_one() + 1
    statement = (
        insert(attempts)
        .values(
            claim_id=claim_id,
            number=number,
            state=AttemptState.UNCLOSED,
            agent_version=request.agent_version,
            trace_id=request.trace_id,
            started_at=now(),
        )
        .returning(*attempts.c)
    )
    try:
        with db.begin_nested():
            return db.execute(statement).mappings().one()
    except IntegrityError as error:
        raise conflict(ALREADY_STARTING.format(claim_id=claim_id)) from error


def start(db: Connection, claim_id: str, request: StartRequest) -> RowMapping:
    """Resume the claim's unclosed attempt, or open a new one if it can be worked."""
    find_claim(db, claim_id)
    attempt = unclosed_attempt(db, claim_id)
    if attempt is not None:
        return resume(db, attempt, request.trace_id)
    if not is_workable(db, claim_id):
        raise conflict(NOT_WORKABLE.format(claim_id=claim_id))
    place = place_of(db, claim_id)
    if place in CANT_START:
        raise conflict(CANT_START[place].format(claim_id=claim_id))
    return open_new(db, claim_id, request)


def close(
    db: Connection, attempt_id: int, state: AttemptState, error: str | None
) -> bool:
    """Close an unclosed attempt as decided or failed; return whether it closed."""
    statement = (
        update(attempts)
        .where(attempts.c.id == attempt_id, attempts.c.state == AttemptState.UNCLOSED)
        .values(state=state, error=error, ended_at=now())
    )
    return db.execute(statement).rowcount == 1


def add_model_call(db: Connection, attempt_id: int, call: ModelCallRequest) -> None:
    """Add one model call's tokens and cost to its attempt's totals."""
    db.execute(
        update(attempts)
        .where(attempts.c.id == attempt_id, attempts.c.state == AttemptState.UNCLOSED)
        .values(
            input_tokens=attempts.c.input_tokens + call.input_tokens,
            output_tokens=attempts.c.output_tokens + call.output_tokens,
            cost=attempts.c.cost + call.cost,
        )
    )


def fail(db: Connection, claim: RowMapping, error: str) -> RowMapping:
    """Close the claim's open attempt as failed with its error, returning it."""
    attempt = open_attempt(db, claim)
    close(db, attempt["id"], AttemptState.FAILED, error)
    return attempt_row(db, attempt["id"])


def record_model_call(
    db: Connection, claim: RowMapping, call: ModelCallRequest
) -> RowMapping:
    """Add a model call to the claim's open attempt, returning the attempt."""
    attempt = open_attempt(db, claim)
    add_model_call(db, attempt["id"], call)
    return attempt_row(db, attempt["id"])


def as_attempt(row: RowMapping) -> Attempt:
    """An attempt's row as the harness sees it."""
    return Attempt(attempt_id=row["id"], **row)
