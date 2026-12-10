"""The agent worker as the app sees it: a single row saying when it last polled for
runs and on which route. It is online when it polled within the last 30 s."""

from datetime import timedelta

from sqlalchemy import Connection, select

from backend.api_models import WorkerStatus
from backend.database import now, upsert, worker
from backend.enums import Route

THE_WORKER = 1
ONLINE_WITHIN = timedelta(seconds=30)


def seen(db: Connection, route: Route) -> None:
    """Record that the worker polled just now, on a route."""
    upsert(db, worker, {"worker_id": THE_WORKER, "last_seen_at": now(), "route": route})


def worker_status(db: Connection) -> WorkerStatus:
    """When the worker last polled, on which route, and whether it's online."""
    row = db.execute(select(worker)).mappings().first()
    if row is None:
        return WorkerStatus(last_seen_at=None, route=None, online=False)
    online = now() - row["last_seen_at"] <= ONLINE_WITHIN
    return WorkerStatus(**row, online=online)
