"""Reading runs: one run as the pages see it, and the run that is active."""

from sqlalchemy import Connection, RowMapping, exists, select

from backend.api_models import Run
from backend.database import ACTIVE_RUN, handlers, run_claims, runs
from backend.errors import not_found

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


def run_view(db: Connection, run_id: int) -> Run:
    """One run, with the name of the handler who started it."""
    row = run_row(db, run_id)
    query = select(handlers.c.name).where(handlers.c.handler_id == row["started_by"])
    fields = {name: row[name] for name in Run.model_fields if name != "started_by"}
    return Run(**fields, started_by=db.execute(query).scalar_one())
