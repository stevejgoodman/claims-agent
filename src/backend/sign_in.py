"""Signing a handler in with their email and password.

Five failures for one email within 15 minutes lock it for 15 minutes; tries while it
is locked aren't counted. A locked email, an unknown one and a wrong password all get
the same answer, and an unknown email is still checked against a dummy hash. On
Postgres, sign-ins for one email take turns, so tries made at once can't all slip in
before the lock.
"""

from datetime import timedelta

from sqlalchemy import Connection, RowMapping, delete, func, insert, select

from backend.accounts import by_email, set_password
from backend.database import now, sign_in_failures
from backend.passwords import needs_rehash, verify
from backend.sessions import open_session

WRONG = "Email or password is wrong."
FAILURES_TO_LOCK = 5
WINDOW = timedelta(minutes=15)
# No failure older than this can count towards a lock
KEPT_FOR = 2 * WINDOW


def take_turns(db: Connection, email: str) -> None:
    """On Postgres, wait for any other sign-in for this email to end first. Locally,
    SQLite lets one transaction write at a time, so of two sign-ins at once for one
    email, one may fail with "database is locked"."""
    if db.dialect.name == "postgresql":
        db.execute(select(func.pg_advisory_xact_lock(func.hashtext(email))))


def record_failure(db: Connection, email: str) -> None:
    """Count a failed sign-in, and forget failures too old to count."""
    db.execute(
        delete(sign_in_failures).where(sign_in_failures.c.failed_at < now() - KEPT_FOR)
    )
    db.execute(insert(sign_in_failures).values(email=email, failed_at=now()))


def locked(db: Connection, email: str) -> bool:
    """Whether an email's last five failures came within 15 minutes, the last of
    them less than 15 minutes ago."""
    query = (
        select(sign_in_failures.c.failed_at)
        .where(sign_in_failures.c.email == email)
        .order_by(sign_in_failures.c.failed_at.desc())
        .limit(FAILURES_TO_LOCK)
    )
    times = list(db.execute(query).scalars())
    return (
        len(times) == FAILURES_TO_LOCK
        and times[0] - times[-1] <= WINDOW
        and now() - times[0] < WINDOW
    )


def sign_in(db: Connection, email: str, password: str) -> tuple[RowMapping, str] | None:
    """Return the handler and a new session's token, or None when the sign-in fails."""
    email = email.strip().lower()
    take_turns(db, email)
    if locked(db, email):
        verify(None, password)
        return None
    handler = by_email(db, email)
    hashed = handler["password_hash"] if handler else None
    matched = verify(hashed, password)
    if handler is None or not matched:
        record_failure(db, email)
        return None
    if hashed is not None and needs_rehash(hashed):
        set_password(db, handler["handler_id"], password)
    db.execute(delete(sign_in_failures).where(sign_in_failures.c.email == email))
    return handler, open_session(db, handler["handler_id"])
