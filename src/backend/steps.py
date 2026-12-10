"""Recording the steps a handler sees on an attempt, as the harness sends them.

A step goes on the claim's latest attempt while that attempt is unclosed, or once it
has decided, since the harness records some steps after the Decision closes it. A
step id the app already has is ignored, so a resumed attempt never repeats a step.
"""

from sqlalchemy import Connection, RowMapping, func, select, update

from backend.attempts import latest_attempt, refuse_stopped
from backend.database import attempts, insert_if_absent, now, steps
from backend.enums import AttemptState, StepKind
from backend.errors import conflict
from backend.models import Step, StepRequest
from backend.reads import find_claim

TAKES_STEPS = {AttemptState.UNCLOSED, AttemptState.DECIDED}
ANOTHER_ATTEMPTS = "Step {step_id} belongs to another attempt."
NO_ATTEMPT = "Claim {claim_id} has no open or decided attempt to record a step on."


def step_attempt(db: Connection, claim_id: str) -> RowMapping:
    """Return the attempt a step on the claim goes on, locked until the request
    ends so its steps are numbered one at a time, or raise a 404 or a 409. An
    unclosed attempt takes steps only while its run is running."""
    find_claim(db, claim_id)
    attempt = latest_attempt(db, claim_id, lock=True)
    if attempt is None or attempt["state"] not in TAKES_STEPS:
        raise conflict(NO_ATTEMPT.format(claim_id=claim_id))
    refuse_stopped(db, attempt)
    return attempt


def add_step(db: Connection, attempt_id: int, request: StepRequest) -> bool:
    """Add the step as the attempt's next, unless its id is known; return whether
    it went in."""
    last = select(func.max(steps.c.number)).where(steps.c.attempt_id == attempt_id)
    row = {
        "step_id": request.step_id,
        "attempt_id": attempt_id,
        "number": (db.execute(last).scalar_one() or 0) + 1,
        "recorded_at": now(),
        "kind": request.kind,
        "line": request.line,
        "sources": [source.model_dump() for source in request.sources],
        "result": request.result,
        "error": request.error,
    }
    return insert_if_absent(db, steps, [row]) == 1


def record(db: Connection, claim_id: str, request: StepRequest) -> Step:
    """Record a step on the claim's attempt and return it as stored."""
    attempt = step_attempt(db, claim_id)
    inserted = add_step(db, attempt["id"], request)
    if inserted and request.kind == StepKind.SECURITY_CHECK:
        db.execute(
            update(attempts)
            .where(attempts.c.id == attempt["id"])
            .values(security_check=request.line)
        )
    query = select(steps).where(
        steps.c.step_id == request.step_id, steps.c.attempt_id == attempt["id"]
    )
    stored = db.execute(query).mappings().first()
    if stored is None:
        raise conflict(ANOTHER_ATTEMPTS.format(step_id=request.step_id))
    return Step(**stored)
