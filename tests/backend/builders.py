"""Putting records straight into the tables, to set claims and runs up for a test."""

from datetime import datetime

from sqlalchemy import Connection, Engine, insert, select

from backend.database import (
    attempts,
    claims,
    decisions,
    expected_decisions,
    now,
    payments,
    run_claims,
    runs,
    worker,
)
from backend.enums import (
    AttemptState,
    DecisionKind,
    LabeledSet,
    PaymentState,
    Route,
    RunKind,
    RunStatus,
)


def add_attempt(
    db: Connection,
    claim_id: str,
    number: int,
    state: AttemptState,
    **values,
) -> int:
    """Add an attempt on a claim, with any other columns given; return its id."""
    defaults = {"agent_version": "v1", "trace_id": "t", "started_at": now()}
    return db.execute(
        insert(attempts)
        .values(
            {**defaults, "claim_id": claim_id, "number": number, "state": state}
            | values
        )
        .returning(attempts.c.id)
    ).scalar_one()


def add_decision(
    db: Connection,
    claim_id: str,
    attempt_id: int,
    kind: DecisionKind,
    payout: float = 0.0,
) -> None:
    """Record a Decision on a claim, straight into the table."""
    db.execute(
        insert(decisions).values(
            claim_id=claim_id,
            attempt_id=attempt_id,
            decision=kind,
            payout=payout,
            section="Policy wording, section 5",
            reason="A reason.",
            decided_by="test",
            decided_at=now(),
            manual_version="2026.2",
        )
    )


def add_payment(
    db: Connection, claim_id: str, state: PaymentState, amount: float = 1500.0
) -> None:
    """Add a Payment on a claim, straight into the table."""
    db.execute(insert(payments).values(claim_id=claim_id, amount=amount, state=state))


def add_run(
    db: Connection,
    kind: RunKind = RunKind.DISPATCH,
    status: RunStatus = RunStatus.RUNNING,
    claim_ids: tuple[str, ...] = (),
    **values,
) -> int:
    """Add a run started by Dana, with its claims in order; return its id."""
    defaults = {
        "started_by": "HND-01",
        "claim_agents": 5,
        "requested_at": now(),
        "heartbeat_at": now(),
        "route": Route.DIRECT if status != RunStatus.REQUESTED else None,
    }
    run_id = db.execute(
        insert(runs)
        .values({**defaults, "kind": kind, "status": status, **values})
        .returning(runs.c.run_id)
    ).scalar_one()
    if claim_ids:
        db.execute(
            insert(run_claims),
            [
                {"run_id": run_id, "position": n, "claim_id": claim_id}
                for n, claim_id in enumerate(claim_ids)
            ],
        )
    return run_id


def worker_seen(db: Connection, at: datetime, route: Route = Route.DIRECT) -> None:
    """Record the worker as last seen at a moment."""
    db.execute(insert(worker).values(worker_id=1, last_seen_at=at, route=route))


def run_of(seeded: Engine, claim_id: str) -> int | None:
    """The run an evaluation copy belongs to."""
    with seeded.connect() as db:
        query = select(claims.c.run_id).where(claims.c.claim_id == claim_id)
        return db.execute(query).scalar_one()


def start_body(run_id: int | None = None) -> dict:
    """What the harness sends to start a claim: in a run, or as one named claim."""
    return {"agent_version": "v", "trace_id": "t", "run_id": run_id}


def hotel(amount: float, nights: int = 0) -> dict:
    """A line for calculate_payout: a hotel night, or an expense with no nights."""
    return {
        "description": "Airport hotel",
        "amount": amount,
        "quantity": 1,
        "kind": "hotel" if nights else "expense",
        "nights": nights,
        "hours": 0,
    }


def payout_body(*lines: dict, benefit: str = "trip_delay", paid_by_others=0.0):
    """What the claim agent sends calculate_payout."""
    return {"benefit": benefit, "lines": list(lines), "paid_by_others": paid_by_others}


def handler_approvals(seeded, count: int) -> list[dict]:
    """Set B claims the handlers approved with a payout of more than $5."""
    query = (
        select(expected_decisions)
        .where(
            expected_decisions.c.labeled_set == LabeledSet.B,
            expected_decisions.c.decision == DecisionKind.APPROVE,
            expected_decisions.c.payout > 5,
        )
        .order_by(expected_decisions.c.claim_id)
        .limit(count)
    )
    with seeded.connect() as db:
        return [dict(row) for row in db.execute(query).mappings()]
