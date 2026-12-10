"""The `/agent` router: every operation the agent calls, keyed by claim and guarded
by the agent key. The app works out the policy, the customer and the open attempt
from the claim, and accepts none of them from the caller."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response

from backend import attempts, decisions, runs, steps
from backend.agent_key import the_agent
from backend.api_models import Run
from backend.calculations import calculate
from backend.dependencies import Database
from backend.gateway_openapi import gateway_openapi
from backend.models import (
    Attempt,
    Claim,
    DecisionRequest,
    EarlierClaim,
    FailRequest,
    ModelCallRequest,
    NextRun,
    NextRunRequest,
    PaidClaim,
    PaymentRequest,
    PayoutRequest,
    Policy,
    StartRequest,
    Step,
    StepRequest,
)
from backend.payout import Calculation
from backend.reads import claim_history, claim_view, find_claim, policy_record
from backend.run_reads import run_view

router = APIRouter(prefix="/agent", dependencies=[Depends(the_agent)])


@router.get("/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, db: Database) -> Claim:
    """Read the claim: the customer's story, the items claimed and the documents."""
    claim = find_claim(db, claim_id)
    attempts.open_attempt(db, claim)
    return claim_view(db, claim)


@router.get("/claims/{claim_id}/policy", operation_id="get_policy")
def get_policy(claim_id: str, db: Database) -> Policy:
    """Read the policy the claim is made under: plan, add-ons, trip and travelers."""
    claim = find_claim(db, claim_id)
    attempts.open_attempt(db, claim)
    return Policy(**policy_record(db, claim["policy_id"]))


@router.get("/claims/{claim_id}/history", operation_id="get_claim_history")
def get_claim_history(claim_id: str, db: Database) -> list[EarlierClaim]:
    """Read the customer's earlier claims and how each ended, oldest filed first."""
    claim = find_claim(db, claim_id)
    attempts.open_attempt(db, claim)
    return claim_history(db, claim)


@router.post("/claims/{claim_id}/payout", operation_id="calculate_payout")
def calculate_payout(
    claim_id: str, request: PayoutRequest, db: Database
) -> Calculation:
    """Work out an approval's payout with InsureCo's payout rules, for this attempt."""
    claim = find_claim(db, claim_id)
    attempt = attempts.open_attempt(db, claim)
    return calculate(db, claim, attempt, request)


@router.post("/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, request: DecisionRequest, db: Database) -> Claim:
    """Record the Decision on the claim, meeting claims manual section 14."""
    decisions.record(db, claim_id, request)
    return claim_view(db, find_claim(db, claim_id))


@router.post("/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, request: PaymentRequest, db: Database) -> PaidClaim:
    """Pay an approved claim, or hold the payment over the approval limit."""
    message = decisions.pay(db, claim_id, request.amount)
    claim = claim_view(db, find_claim(db, claim_id))
    return PaidClaim(**claim.model_dump(), message=message)


@router.post("/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, request: StartRequest, db: Database) -> Attempt:
    """Open a new attempt on the claim, or resume its unclosed one."""
    return attempts.as_attempt(attempts.start(db, claim_id, request))


@router.post("/claims/{claim_id}/fail", operation_id="fail_claim")
def fail_claim(claim_id: str, request: FailRequest, db: Database) -> Attempt:
    """Close the claim's open attempt as failed, with its error."""
    failed = attempts.fail(db, find_claim(db, claim_id), request.error)
    return attempts.as_attempt(failed)


@router.post("/claims/{claim_id}/model-calls", operation_id="record_model_call")
def record_model_call(
    claim_id: str, request: ModelCallRequest, db: Database
) -> Attempt:
    """Add one model call's tokens and cost to the open attempt's totals."""
    attempt = attempts.record_model_call(db, find_claim(db, claim_id), request)
    return attempts.as_attempt(attempt)


@router.post("/claims/{claim_id}/steps", operation_id="record_step")
def record_step(claim_id: str, request: StepRequest, db: Database) -> Step:
    """Record one step on the claim's attempt, ignoring a step id already recorded."""
    return steps.record(db, claim_id, request)


@router.get("/openapi.json", operation_id="get_gateway_openapi")
def get_gateway_openapi(request: Request) -> dict[str, Any]:
    """The Gateway's OpenAPI file: the claim agent's six operations."""
    return gateway_openapi(request.app, str(request.base_url))


@router.post(
    "/runs/next",
    operation_id="next_run",
    response_model=NextRun,
    responses={204: {"description": "No run is waiting"}},
)
def next_run(request: NextRunRequest, db: Database) -> NextRun | Response:
    """Poll for a run: take the oldest requested one, or get a 204 when none waits."""
    taken = runs.take_next(db, request.route)
    return taken if taken is not None else Response(status_code=204)


@router.post("/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: int, db: Database) -> Run:
    """Finish a running run, storing a dispatch's summary or an evaluation's scores."""
    runs.finish(db, run_id)
    return run_view(db, run_id)


@router.post("/runs/stop", operation_id="stop_runs")
def stop_runs(db: Database) -> list[int]:
    """Mark every running run stopped, as the worker does when it starts and exits."""
    return runs.stop_running(db)
