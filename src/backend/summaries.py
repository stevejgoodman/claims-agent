"""A dispatch's summary, built from its claims as they stand, with no model."""

from backend.api_models import DispatchSummary, HeldPayout, RunClaim
from backend.enums import DecisionKind, Place
from backend.places import DISPATCHABLE


def summarize(run_claims: list[RunClaim]) -> DispatchSummary:
    """Count each decided claim's Decision once, a held approval included, and list
    the held Payments, the claims left for a handler and those for the next
    dispatch."""
    decided = [
        claim.decision
        for claim in run_claims
        if claim.place not in DISPATCHABLE and claim.decision is not None
    ]
    return DispatchSummary(
        approved=decided.count(DecisionKind.APPROVE),
        declined=decided.count(DecisionKind.DECLINE),
        referred=decided.count(DecisionKind.REFER),
        waiting_for_sign_off=[
            HeldPayout(claim_id=claim.claim_id, payout=claim.payout or 0.0)
            for claim in run_claims
            if claim.place == Place.WAITING_FOR_SIGN_OFF
        ],
        left_for_handler=[
            claim.claim_id
            for claim in run_claims
            if claim.place == Place.LEFT_FOR_HANDLER
        ],
        for_next_dispatch=[
            claim.claim_id for claim in run_claims if claim.place in DISPATCHABLE
        ],
    )
