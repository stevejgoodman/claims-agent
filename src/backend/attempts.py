"""Attempts: starting or resuming one on a claim, finding the open one, closing it,
and adding a model call to its totals.

Each change to an attempt is a conditional update on its state being unclosed, so a
retry or a race can't close it twice.
"""

from sqlalchemy import Connection, RowMapping, exists, func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError

from backend.database import ACTIVE_RUN, attempts, claims, now
from backend.enums import AttemptState, Place, RunStatus
from backend.errors import conflict
from backend.models import Attempt, ModelCallRequest, StartRequest
from backend.places import in_queue, place_of
from backend.reads import find_claim
from backend.run_reads import in_run, run_row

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
RUN_NOT_RUNNING = "Run {run_id} isn't running, so it can't work claim {claim_id}."
NOT_IN_RUN = "Claim {claim_id} isn't one of run {run_id}'s claims."
COPY_NEEDS_ITS_RUN = (
    "Claim {claim_id} is an evaluation copy, so only its evaluation can work it."
)
IN_ANOTHER_RUN = "Claim {claim_id} is being worked by run {run_id}."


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
    """Return the attempt open on a claim, or raise a 409. An attempt in a run is
    open only while that run is running, which stays so until the work is recorded."""
    claim_id = claim["claim_id"]
    attempt = unclosed_attempt(db, claim_id)
    if attempt is None:
        raise conflict(NO_OPEN_ATTEMPT.format(claim_id=claim_id))
    refuse_stopped(db, attempt)
    return attempt


def refuse_stopped(db: Connection, attempt: RowMapping) -> None:
    """Raise a 409 when an unclosed attempt's run isn't running, so a stopped run's
    claim agent can't carry on."""
    run_id = attempt["run_id"]
    if (
        attempt["state"] == AttemptState.UNCLOSED
        and run_id is not None
        and not running(db, run_id)
    ):
        raise conflict(
            RUN_NOT_RUNNING.format(run_id=run_id, claim_id=attempt["claim_id"])
        )


def running(db: Connection, run_id: int) -> bool:
    """Whether a run is running, locked against a stop until the transaction ends."""
    return run_row(db, run_id, share=True)["status"] == RunStatus.RUNNING


def is_workable(db: Connection, claim_id: str) -> bool:
    """Whether a claim is in the queue or is an evaluation copy."""
    query = select(
        exists().where(
            claims.c.claim_id == claim_id,
            or_(claims.c.source_claim_id.is_not(None), in_queue),
        )
    )
    return db.execute(query).scalar_one()


def attempt_row(db: Connection, attempt_id: int) -> RowMapping:
    """Return one attempt's row."""
    query = select(attempts).where(attempts.c.id == attempt_id)
    return db.execute(query).mappings().one()


def resume(db: Connection, attempt: RowMapping, request: StartRequest) -> RowMapping:
    """Carry on an unclosed attempt, under the harness's new trace, as part of the run
    resuming it (none for one named claim)."""
    db.execute(
        update(attempts)
        .where(attempts.c.id == attempt["id"])
        .values(trace_id=request.trace_id, run_id=request.run_id)
    )
    return attempt_row(db, attempt["id"])


def refuse_outside_run(db: Connection, claim_id: str, run_id: int) -> None:
    """Raise a 409 unless the run is running and the claim is one of its own. The
    run is locked against a stop until the attempt is recorded."""
    if not running(db, run_id):
        raise conflict(RUN_NOT_RUNNING.format(run_id=run_id, claim_id=claim_id))
    if not in_run(db, run_id, claim_id):
        raise conflict(NOT_IN_RUN.format(claim_id=claim_id, run_id=run_id))


def refuse_named(db: Connection, claim: RowMapping, attempt: RowMapping | None) -> None:
    """Raise a 409 when one named claim is an evaluation copy, or has an unclosed
    attempt in an active run."""
    claim_id = claim["claim_id"]
    if claim["source_claim_id"] is not None:
        raise conflict(COPY_NEEDS_ITS_RUN.format(claim_id=claim_id))
    working = attempt["run_id"] if attempt else None
    if working is not None and run_row(db, working)["status"] in ACTIVE_RUN:
        raise conflict(IN_ANOTHER_RUN.format(claim_id=claim_id, run_id=working))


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
            run_id=request.run_id,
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
    claim = find_claim(db, claim_id)
    attempt = unclosed_attempt(db, claim_id)
    if request.run_id is None:
        refuse_named(db, claim, attempt)
    else:
        refuse_outside_run(db, claim_id, request.run_id)
    if attempt is not None:
        return resume(db, attempt, request)
    if not is_workable(db, claim_id):
        raise conflict(NOT_WORKABLE.format(claim_id=claim_id))
    place = place_of(db, claim_id)
    if place in CANT_START:
        raise conflict(CANT_START[place].format(claim_id=claim_id))
    return open_new(db, claim_id, request)


def close(
    db: Connection, attempt_id: int, state: AttemptState, error: str | None
) -> None:
    """Close an unclosed attempt as decided or failed."""
    db.execute(
        update(attempts)
        .where(attempts.c.id == attempt_id, attempts.c.state == AttemptState.UNCLOSED)
        .values(state=state, error=error, ended_at=now())
    )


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
