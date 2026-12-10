"""Scoring an evaluation against the handlers' decisions, with Phase 1's `is_right`
and `mistake_cost`. A copy the agent didn't decide counts as a referral paying
nothing, and a held approval counts like any other."""

from statistics import fmean

from sqlalchemy import Connection, RowMapping, select

from backend.api_models import Measures, RunClaim, ScoredClaim
from backend.database import expected_decisions
from backend.enums import DecisionKind, LabeledSet
from backend.money import cents
from backend.run_reads import run_claims_of, run_seconds
from evals.scoring import is_right, mistake_cost


def answer_of(claim: RunClaim) -> dict:
    """The agent's answer on a copy, as Phase 1's scoring reads it."""
    if claim.decision is None:
        return {"decision": DecisionKind.REFER, "payout": 0.0}
    return {"decision": claim.decision, "payout": claim.payout or 0.0}


def scored(claim: RunClaim, expected: dict) -> ScoredClaim:
    """Put a copy beside the handler's decision on its original."""
    answer = answer_of(claim)
    return ScoredClaim(
        **claim.model_dump(),
        handler_decision=expected["decision"],
        handler_payout=expected["payout"],
        right=is_right(answer, expected),
        mistake_cost=cents(mistake_cost(answer, expected)),
    )


def expected_of(db: Connection, labeled_set: LabeledSet) -> dict[str, dict]:
    """The handlers' decisions and payouts on a labeled set's claims, by claim."""
    query = select(
        expected_decisions.c.claim_id,
        expected_decisions.c.decision,
        expected_decisions.c.payout,
    ).where(expected_decisions.c.labeled_set == labeled_set)
    return {row["claim_id"]: dict(row) for row in db.execute(query).mappings()}


def scored_claims(db: Connection, run: RowMapping) -> list[ScoredClaim]:
    """An evaluation's copies, each beside the handler's decision on its original."""
    expected = expected_of(db, run["labeled_set"])
    return [
        scored(claim, expected[str(claim.source_claim_id)])
        for claim in run_claims_of(db, run)
    ]


def measures(claims: list[ScoredClaim], seconds: float) -> Measures:
    """An evaluation's measures from its scored copies and how long it took. They
    mirror Phase 1's `run_scores`, without its measures that divide by zero on a
    small set."""
    answers = [claim.decision or DecisionKind.REFER for claim in claims]
    return Measures(
        decision_accuracy=fmean(
            answer == claim.handler_decision
            for answer, claim in zip(answers, claims, strict=True)
        ),
        accuracy=fmean(claim.right for claim in claims),
        cost_of_mistakes=cents(sum(claim.mistake_cost for claim in claims)),
        straight_through=fmean(answer != DecisionKind.REFER for answer in answers),
        model_cost_per_claim=fmean(claim.cost for claim in claims),
        seconds_per_claim=fmean(claim.seconds for claim in claims),
        run_seconds=seconds,
    )


def score(db: Connection, run: RowMapping) -> Measures:
    """Score a finished evaluation."""
    return measures(scored_claims(db, run), run_seconds(run))
