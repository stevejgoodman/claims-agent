"""The queue as the queue page shows it."""

from sqlalchemy import Connection

from backend.api_models import QueueClaim
from backend.database import claims, decisions
from backend.places import queue


def queue_view(db: Connection) -> list[QueueClaim]:
    """The queue as the queue page shows it: each claim with its place, and its
    Decision and payout once it has one."""
    # An alias, so the place's own look at decisions isn't correlated with it
    decision = decisions.alias("decision")
    query = (
        queue()
        .add_columns(
            claims.c.claim_type,
            claims.c.amount_claimed,
            decision.c.decision,
            decision.c.payout,
        )
        .outerjoin(decision, decision.c.claim_id == claims.c.claim_id)
    )
    return [QueueClaim(**row) for row in db.execute(query).mappings()]
