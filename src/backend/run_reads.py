"""Reading runs: one run as the pages see it, the run that is active, and a run's
claims with their cost and time in it.

A claim's cost in a run is the cost of its attempts whose run is that one, so a
resumed attempt's cost counts with the run that resumed it. Its time is the time of
those attempts, each counted only from the run's start to its end (or to now).
"""

from collections import defaultdict
from datetime import datetime

from sqlalchemy import Connection, RowMapping, Select, exists, select

from backend.api_models import CurrentRun, DispatchPage, Run, RunClaim
from backend.database import (
    ACTIVE_RUN,
    attempts,
    claims,
    handlers,
    now,
    run_claims,
    runs,
)
from backend.enums import RunKind
from backend.errors import not_found
from backend.places import decision_beside as decision
from backend.places import place
from backend.worker import worker_status

RUN_NOT_FOUND = "Run {run_id} wasn't found."


def run_row(db: Connection, run_id: int, share: bool = False) -> RowMapping:
    """Return one run's row, or raise a 404. With `share`, the row is locked against
    changes (such as a stop) until the transaction ends."""
    query = select(runs).where(runs.c.run_id == run_id)
    if share:
        query = query.with_for_update(read=True)
    row = db.execute(query).mappings().first()
    if row is None:
        raise not_found(RUN_NOT_FOUND.format(run_id=run_id))
    return row


def run_claim_ids(db: Connection, run_id: int) -> list[str]:
    """A run's claims, in the order they are worked."""
    query = (
        select(run_claims.c.claim_id)
        .where(run_claims.c.run_id == run_id)
        .order_by(run_claims.c.position)
    )
    return list(db.execute(query).scalars())


def in_run(db: Connection, run_id: int, claim_id: str) -> bool:
    """Whether a claim is one of a run's claims."""
    query = select(
        exists().where(run_claims.c.run_id == run_id, run_claims.c.claim_id == claim_id)
    )
    return db.execute(query).scalar_one()


def active_run(db: Connection) -> RowMapping | None:
    """Return the run that is requested or running, if there is one."""
    query = select(runs).where(runs.c.status.in_(ACTIVE_RUN))
    return db.execute(query).mappings().first()


def named_runs() -> Select:
    """Runs, each with the name of the handler who started it."""
    return select(runs, handlers.c.name.label("started_by_name")).join(
        handlers, handlers.c.handler_id == runs.c.started_by
    )


def as_run(row: RowMapping) -> Run:
    """A row of `named_runs` as the pages see it."""
    return Run(**{name: row[name] for name in Run.model_fields})


def run_view(db: Connection, run_id: int) -> Run:
    """One run, with the name of the handler who started it, or a 404."""
    query = named_runs().where(runs.c.run_id == run_id)
    row = db.execute(query).mappings().first()
    if row is None:
        raise not_found(RUN_NOT_FOUND.format(run_id=run_id))
    return as_run(row)


def seconds_between(start: datetime | None, end: datetime | None) -> float:
    """The seconds from a start to an end, or now; none before it starts."""
    if start is None:
        return 0.0
    return max(((end or now()) - start).total_seconds(), 0.0)


def run_seconds(run: RowMapping) -> float:
    """How long a run has taken, from when the worker took it to its end, or now."""
    return seconds_between(run["started_at"], run["ended_at"])


def work_in_run(
    db: Connection, run: RowMapping
) -> tuple[defaultdict[str, float], defaultdict[str, float]]:
    """Each claim's model cost and seconds of work in a run, from its attempts."""
    query = select(attempts).where(attempts.c.run_id == run["run_id"])
    cost: defaultdict[str, float] = defaultdict(float)
    seconds: defaultdict[str, float] = defaultdict(float)
    for attempt in db.execute(query).mappings():
        cost[attempt["claim_id"]] += attempt["cost"]
        seconds[attempt["claim_id"]] += seconds_in_run(
            attempt, run["started_at"], run["ended_at"]
        )
    return cost, seconds


def seconds_in_run(
    attempt: RowMapping, run_started: datetime | None, run_ended: datetime | None
) -> float:
    """An attempt's seconds, counted only from its run's start to its end (or to
    now). An attempt in no run counts from its own start to its end (or to now)."""
    start = max(attempt["started_at"], run_started or attempt["started_at"])
    ends = [end for end in (attempt["ended_at"], run_ended) if end]
    return seconds_between(start, min(ends, default=None))


def run_claims_of(db: Connection, run: RowMapping) -> list[RunClaim]:
    """A run's claims in order, each with its place, Decision, cost and time."""
    query = (
        select(
            claims.c.claim_id,
            claims.c.source_claim_id,
            place,
            decision.c.decision,
            decision.c.payout,
        )
        .join(run_claims, run_claims.c.claim_id == claims.c.claim_id)
        .outerjoin(decision, decision.c.claim_id == claims.c.claim_id)
        .where(run_claims.c.run_id == run["run_id"])
        .order_by(run_claims.c.position)
    )
    cost, seconds = work_in_run(db, run)
    return [
        RunClaim(**row, cost=cost[row["claim_id"]], seconds=seconds[row["claim_id"]])
        for row in db.execute(query).mappings()
    ]


def latest_run(db: Connection, kind: RunKind | None = None) -> RowMapping | None:
    """The newest run of `named_runs`, of one kind if given, or None."""
    query = named_runs().order_by(runs.c.run_id.desc()).limit(1)
    if kind is not None:
        query = query.where(runs.c.kind == kind)
    return db.execute(query).mappings().first()


def current_run(db: Connection) -> CurrentRun:
    """The latest run, whatever its status, and the agent worker's state."""
    row = latest_run(db)
    return CurrentRun(
        run=as_run(row) if row is not None else None, worker=worker_status(db)
    )


def latest_dispatch(db: Connection) -> DispatchPage | None:
    """The newest dispatch with its claims, cost and time, or None."""
    row = latest_run(db, RunKind.DISPATCH)
    if row is None:
        return None
    run_claims_now = run_claims_of(db, row)
    return DispatchPage(
        run=as_run(row),
        claims=run_claims_now,
        cost=sum(claim.cost for claim in run_claims_now),
        seconds=run_seconds(row),
    )


def evaluations(db: Connection) -> list[Run]:
    """Every evaluation, newest first, with its measures once it has finished."""
    query = (
        named_runs()
        .where(runs.c.kind == RunKind.EVALUATION)
        .order_by(runs.c.run_id.desc())
    )
    return [as_run(row) for row in db.execute(query).mappings()]
