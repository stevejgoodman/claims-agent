"""The platform's settings: each one's current value is its latest change."""

from sqlalchemy import Connection, RowMapping, insert, select

from backend.api_models import SettingChange, Settings
from backend.database import handlers, now, setting_changes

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


def change(db: Connection, name: str, value: float, handler_id: str) -> None:
    """Change a setting, recording who changed it and when."""
    db.execute(
        insert(setting_changes).values(
            name=name, value=value, changed_by=handler_id, changed_at=now()
        )
    )


def changes_of(db: Connection, name: str) -> list[RowMapping]:
    """Every change to a setting, newest first, with the name of the handler who
    made it (none for the seed)."""
    query = (
        select(setting_changes, handlers.c.name.label("handler_name"))
        .outerjoin(handlers, handlers.c.handler_id == setting_changes.c.changed_by)
        .where(setting_changes.c.name == name)
        .order_by(setting_changes.c.id.desc())
    )
    return list(db.execute(query).mappings())


def settings_view(db: Connection) -> Settings:
    """The approval limit in force, and its changes newest first."""
    changes = [
        SettingChange(
            value=row["value"],
            changed_by=row["handler_name"],
            changed_at=row["changed_at"],
        )
        for row in changes_of(db, APPROVAL_LIMIT)
    ]
    return Settings(approval_limit=approval_limit(db), changes=changes)
