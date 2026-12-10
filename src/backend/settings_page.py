"""The settings as the settings page shows them."""

from sqlalchemy import Connection

from backend.api_models import SettingChange, Settings
from backend.settings import APPROVAL_LIMIT, approval_limit, changes_of


def settings_view(db: Connection) -> Settings:
    """The approval limit in force, and its changes newest first."""
    changes = [
        SettingChange(
            value=row["value"],
            changed_by_name=row["handler_name"],
            changed_at=row["changed_at"],
        )
        for row in changes_of(db, APPROVAL_LIMIT)
    ]
    return Settings(approval_limit=approval_limit(db), changes=changes)
