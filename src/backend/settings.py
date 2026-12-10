"""The platform's settings: each one's current value is its latest change."""

from sqlalchemy import Connection, select

from backend.database import setting_changes

APPROVAL_LIMIT = "approval_limit"


def current(db: Connection, name: str):
    """Return a setting's current value: the value of its latest change."""
    query = (
        select(setting_changes.c.value)
        .where(setting_changes.c.name == name)
        .order_by(setting_changes.c.id.desc())
        .limit(1)
    )
    return db.execute(query).scalar_one()


def approval_limit(db: Connection) -> float:
    """The largest payout that can be paid without a handler's sign-off."""
    return float(current(db, APPROVAL_LIMIT))
