"""What the agent reads: a claim, its policy and the customer's history."""

from sqlalchemy import Connection, RowMapping, select

from backend.database import (
    calculations,
    claims,
    decisions,
    earlier_claims,
    labeled_set_claims,
    payments,
    policies,
)
from backend.enums import DecisionKind, LabeledSet, PaymentState
from backend.errors import not_found
from backend.models import Claim, Decision, EarlierClaim, Payment

OUTCOMES = {
    DecisionKind.APPROVE: "approved",
    DecisionKind.DECLINE: "declined",
    DecisionKind.REFER: "referred",
}


def find_claim(db: Connection, claim_id: str) -> RowMapping:
    """Return one claim's row, or raise a 404."""
    row = db.execute(select(claims).where(claims.c.claim_id == claim_id)).mappings()
    claim = row.first()
    if claim is None:
        raise not_found(f"Claim {claim_id} wasn't found.")
    return claim


def decision_of(db: Connection, claim_id: str) -> Decision | None:
    """Return the Decision on a claim, with its Calculation, if one is recorded."""
    query = (
        select(decisions, calculations.c.lines)
        .outerjoin(calculations, calculations.c.id == decisions.c.calculation_id)
        .where(decisions.c.claim_id == claim_id)
    )
    row = db.execute(query).mappings().first()
    if row is None:
        return None
    return Decision(**{**row, "calculation": row["lines"]})


def payment_row(db: Connection, claim_id: str) -> RowMapping | None:
    """Return the row of the Payment on a claim, if it has one."""
    query = select(payments).where(payments.c.claim_id == claim_id)
    return db.execute(query).mappings().first()


def payment_of(db: Connection, claim_id: str) -> Payment | None:
    """Return the Payment on a claim, if it has one."""
    row = payment_row(db, claim_id)
    return Payment(**row) if row else None


def claim_view(db: Connection, claim: RowMapping) -> Claim:
    """A claim as the agent sees it, with its Decision and Payment."""
    return Claim(
        **claim,
        decision=decision_of(db, claim["claim_id"]),
        payment=payment_of(db, claim["claim_id"]),
    )


def policy_record(db: Connection, policy_id: str) -> dict:
    """Return a policy's record, as the payout rules read it."""
    query = select(policies).where(policies.c.policy_id == policy_id)
    return dict(db.execute(query).mappings().one())


def queue_decisions(db: Connection, claim: RowMapping) -> list[EarlierClaim]:
    """The customer's other queue claims that have a Decision, as earlier claims."""
    query = (
        select(claims, decisions.c.decision, payments.c.amount, payments.c.state)
        .join(decisions, decisions.c.claim_id == claims.c.claim_id)
        .join(labeled_set_claims, labeled_set_claims.c.claim_id == claims.c.claim_id)
        .outerjoin(payments, payments.c.claim_id == claims.c.claim_id)
        .where(
            claims.c.customer_id == claim["customer_id"],
            claims.c.claim_id != claim["claim_id"],
            claims.c.source_claim_id.is_(None),
            labeled_set_claims.c.labeled_set == LabeledSet.A,
        )
    )
    return [
        EarlierClaim(
            claim_id=row["claim_id"],
            filed_on=row["submitted_on"],
            incident_date=row["incident_date"],
            claim_type=row["claim_type"],
            summary=row["summary"],
            outcome=OUTCOMES[row["decision"]],
            amount_paid=row["amount"] if row["state"] == PaymentState.PAID else 0.0,
        )
        for row in db.execute(query).mappings()
    ]


def claim_history(db: Connection, claim: RowMapping) -> list[EarlierClaim]:
    """The customer's seeded earlier claims, then, unless the claim is an
    evaluation copy, their other decided queue claims, oldest filed first."""
    query = select(earlier_claims).where(
        earlier_claims.c.customer_id == claim["customer_id"]
    )
    seeded = [EarlierClaim(**row) for row in db.execute(query).mappings()]
    decided = [] if claim["source_claim_id"] else queue_decisions(db, claim)
    return sorted(seeded + decided, key=lambda earlier: earlier.filed_on)
