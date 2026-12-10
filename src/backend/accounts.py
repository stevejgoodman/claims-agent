"""Handlers' accounts: finding one by email and setting a password."""

from sqlalchemy import Connection, RowMapping, func, select, update

from backend.database import handlers
from backend.passwords import hash_password


def by_email(db: Connection, email: str) -> RowMapping | None:
    """Return the handler with an email, whatever its case, if there is one."""
    query = select(handlers).where(func.lower(handlers.c.email) == email.lower())
    return db.execute(query).mappings().first()


def set_password(db: Connection, handler_id: str, password: str) -> bool:
    """Store a hash of a handler's new password; return whether the handler exists."""
    statement = (
        update(handlers)
        .where(handlers.c.handler_id == handler_id)
        .values(password_hash=hash_password(password))
    )
    return db.execute(statement).rowcount == 1
