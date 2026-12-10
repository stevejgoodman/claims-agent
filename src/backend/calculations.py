"""Calculations, each kept against the attempt that worked it out.

An approval's payout must be the total of its attempt's latest Calculation.
"""

from sqlalchemy import Connection, RowMapping, insert, select

from backend.database import calculations, now
from backend.payout import Calculation


def keep_calculation(
    db: Connection, attempt: RowMapping, calculation: Calculation
) -> None:
    """Keep a Calculation against the attempt that worked it out."""
    db.execute(
        insert(calculations).values(
            attempt_id=attempt["id"],
            claim_id=attempt["claim_id"],
            lines=[line.model_dump() for line in calculation.lines],
            total=calculation.total,
            needs_sign_off=calculation.needs_sign_off,
            calculated_at=now(),
        )
    )


def latest_calculation(db: Connection, attempt_id: int) -> RowMapping | None:
    """Return the attempt's latest Calculation, if it has worked one out."""
    query = (
        select(calculations)
        .where(calculations.c.attempt_id == attempt_id)
        .order_by(calculations.c.id.desc())
        .limit(1)
    )
    return db.execute(query).mappings().first()
