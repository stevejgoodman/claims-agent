"""Runs from request to end: a handler requests a dispatch or an evaluation, and the
agent worker takes it, works it and finishes it.

Only one run is requested or running at a time. Before a run is requested, any
active run whose heartbeat is more than 60 s old is marked stopped, so a dead worker
never blocks the platform. A requested run's heartbeat starts when it is requested.
"""

from datetime import timedelta

from sqlalchemy import Connection, insert, select, update
from sqlalchemy.exc import IntegrityError

from backend.database import (
    ACTIVE_RUN,
    claims,
    labeled_set_claims,
    now,
    run_claims,
    runs,
)
from backend.enums import LabeledSet, Route, RunKind, RunStatus
from backend.errors import conflict, falls_short
from backend.models import NextRun
from backend.places import DISPATCHABLE, place, queue
from backend.run_reads import active_run, run_claim_ids, run_claims_of, run_row
from backend.scores import score
from backend.summaries import summarize
from backend.worker import seen, worker_status

STALE_AFTER = timedelta(seconds=60)
# A copy's id is its original's with the evaluation's, such as CLM-1104-E7
COPY_ID = "{claim_id}-E{run_id}"

RUN_ACTIVE = "{run} is {status}."
A_RUN = {RunKind.DISPATCH: "A dispatch", RunKind.EVALUATION: "An evaluation"}
WORKER_OFFLINE = "The agent worker isn't running."
NOTHING_TO_DISPATCH = "The queue has no waiting or in-progress claims."
NO_TINY_SECURITY_SET = "The security set has no tiny subset."
NOTHING_TO_EVALUATE = "That labeled set has no claims to evaluate."
NOT_RUNNING = "Run {run_id} isn't running."
ONE_ACTIVE_RUN = "one_active_run"


def stop_stale(db: Connection) -> None:
    """Mark stopped any active run whose heartbeat is more than 60 s old."""
    db.execute(
        update(runs)
        .where(runs.c.status.in_(ACTIVE_RUN), runs.c.heartbeat_at < now() - STALE_AFTER)
        .values(status=RunStatus.STOPPED, ended_at=now())
    )


def busy(db: Connection) -> str:
    """Say which run is active, such as "A dispatch is running."."""
    run = active_run(db)
    if run is None:
        return RUN_ACTIVE.format(run="Another run", status="starting")
    return RUN_ACTIVE.format(run=A_RUN[run["kind"]], status=run["status"])


def refuse_unless_free(db: Connection) -> None:
    """Stop stale runs, then raise a 409 while another run is active, or when the
    worker is offline."""
    stop_stale(db)
    if active_run(db) is not None:
        raise conflict(busy(db))
    if not worker_status(db).online:
        raise conflict(WORKER_OFFLINE)


def new_run(db: Connection, handler_id: str, values: dict) -> int:
    """Record a requested run and return its id, or raise a 409 when another run
    became active first."""
    requested = now()
    statement = (
        insert(runs)
        .values(
            status=RunStatus.REQUESTED,
            started_by=handler_id,
            requested_at=requested,
            heartbeat_at=requested,
            **values,
        )
        .returning(runs.c.run_id)
    )
    try:
        with db.begin_nested():
            return db.execute(statement).scalar_one()
    except IntegrityError as error:
        if ONE_ACTIVE_RUN not in str(error.orig):
            raise
        raise conflict(busy(db)) from error


def put_claims(db: Connection, run_id: int, claim_ids: list[str]) -> None:
    """Record a run's claims in the order they are worked."""
    db.execute(
        insert(run_claims),
        [
            {"run_id": run_id, "position": position, "claim_id": claim_id}
            for position, claim_id in enumerate(claim_ids)
        ],
    )


def request_dispatch(db: Connection, handler_id: str, claim_agents: int) -> int:
    """Request a dispatch of every waiting and in-progress queue claim, oldest
    submitted first; return its id."""
    refuse_unless_free(db)
    chosen = queue().where(place.in_(DISPATCHABLE))
    claim_ids = [row.claim_id for row in db.execute(chosen)]
    if not claim_ids:
        raise conflict(NOTHING_TO_DISPATCH)
    values = {"kind": RunKind.DISPATCH, "claim_agents": claim_agents}
    run_id = new_run(db, handler_id, values)
    put_claims(db, run_id, claim_ids)
    return run_id


def originals(db: Connection, labeled_set: LabeledSet, tiny: bool) -> list[dict]:
    """A labeled set's claims, or its tiny ones, oldest submitted first."""
    query = (
        select(claims)
        .join(labeled_set_claims, labeled_set_claims.c.claim_id == claims.c.claim_id)
        .where(labeled_set_claims.c.labeled_set == labeled_set)
        .order_by(claims.c.submitted_on, claims.c.claim_id)
    )
    if tiny:
        query = query.where(labeled_set_claims.c.tiny)
    return [dict(row) for row in db.execute(query).mappings()]


def make_copies(db: Connection, run_id: int, records: list[dict]) -> list[str]:
    """Copy each claim as the evaluation's own; return the copies' ids in order."""
    copy_ids = [
        COPY_ID.format(claim_id=record["claim_id"], run_id=run_id) for record in records
    ]
    db.execute(
        insert(claims),
        [
            {
                **record,
                "claim_id": copy_id,
                "source_claim_id": record["claim_id"],
                "run_id": run_id,
            }
            for record, copy_id in zip(records, copy_ids, strict=True)
        ],
    )
    return copy_ids


def request_evaluation(
    db: Connection,
    handler_id: str,
    labeled_set: LabeledSet,
    tiny: bool,
    claim_agents: int,
) -> int:
    """Request an evaluation with a copy of each of the set's claims; return its id."""
    if tiny and labeled_set == LabeledSet.SECURITY:
        raise falls_short(NO_TINY_SECURITY_SET)
    refuse_unless_free(db)
    records = originals(db, labeled_set, tiny)
    if not records:
        raise conflict(NOTHING_TO_EVALUATE)
    values = {
        "kind": RunKind.EVALUATION,
        "claim_agents": claim_agents,
        "labeled_set": labeled_set,
        "tiny": tiny,
    }
    run_id = new_run(db, handler_id, values)
    put_claims(db, run_id, make_copies(db, run_id, records))
    return run_id


def heartbeat(db: Connection) -> None:
    """Record that the worker is still working its running run."""
    db.execute(
        update(runs)
        .where(runs.c.status == RunStatus.RUNNING)
        .values(heartbeat_at=now())
    )


def take_next(db: Connection, route: Route) -> NextRun | None:
    """Record the worker's poll, then take the oldest requested run, giving it the
    worker's route, or return None when there's none."""
    seen(db, route)
    heartbeat(db)
    oldest = (
        select(runs.c.run_id)
        .where(runs.c.status == RunStatus.REQUESTED)
        .order_by(runs.c.run_id)
        .limit(1)
    )
    run_id = db.execute(oldest).scalar_one_or_none()
    if run_id is None:
        return None
    started = now()
    taken = db.execute(
        update(runs)
        .where(runs.c.run_id == run_id, runs.c.status == RunStatus.REQUESTED)
        .values(
            status=RunStatus.RUNNING,
            route=route,
            started_at=started,
            heartbeat_at=started,
        )
    )
    if taken.rowcount == 0:
        return None
    run = run_row(db, run_id)
    return NextRun(
        run_id=run_id,
        kind=run["kind"],
        claim_ids=run_claim_ids(db, run_id),
        claim_agents=run["claim_agents"],
    )


def finish(db: Connection, run_id: int) -> None:
    """Mark a running run finished, then store a dispatch's summary or an
    evaluation's measures as its claims stand at its end; or raise a 404 or a 409."""
    finished = db.execute(
        update(runs)
        .where(runs.c.run_id == run_id, runs.c.status == RunStatus.RUNNING)
        .values(status=RunStatus.FINISHED, ended_at=now())
    )
    if finished.rowcount == 0:
        run_row(db, run_id)
        raise conflict(NOT_RUNNING.format(run_id=run_id))
    run = run_row(db, run_id)
    if run["kind"] == RunKind.DISPATCH:
        outcome = {"summary": summarize(run_claims_of(db, run)).model_dump()}
    else:
        outcome = {"measures": score(db, run).model_dump()}
    db.execute(update(runs).where(runs.c.run_id == run_id).values(outcome))


def stop_running(db: Connection) -> list[int]:
    """Mark every running run stopped; return their ids."""
    statement = (
        update(runs)
        .where(runs.c.status == RunStatus.RUNNING)
        .values(status=RunStatus.STOPPED, ended_at=now())
        .returning(runs.c.run_id)
    )
    return list(db.execute(statement).scalars())
