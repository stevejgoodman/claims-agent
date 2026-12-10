"""The shapes the `/api` router takes and answers with, for the handler pages."""

from datetime import date, datetime

from pydantic import BaseModel, Field

from backend.enums import (
    FEWEST_CLAIM_AGENTS,
    MOST_CLAIM_AGENTS,
    DecisionKind,
    LabeledSet,
    Place,
    Route,
    RunKind,
    RunStatus,
)
from backend.models import Attempt, Claim, Step
from backend.money import Dollars


class Health(BaseModel):
    """The app is up."""

    ok: bool


class SignInRequest(BaseModel):
    """A handler's email and password."""

    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class Handler(BaseModel):
    """One of InsureCo's claims handlers."""

    handler_id: str
    name: str
    email: str
    role: str
    can_sign_off_over_limit: bool


class WorkerStatus(BaseModel):
    """When the agent worker last polled for runs, on which route, and whether that
    was recent enough to call it online."""

    last_seen_at: datetime | None
    route: Route | None
    online: bool


class DispatchRequest(BaseModel):
    """A dispatch of the queue's waiting and in-progress claims."""

    claim_agents: int = Field(ge=FEWEST_CLAIM_AGENTS, le=MOST_CLAIM_AGENTS)


class EvaluationRequest(BaseModel):
    """An evaluation of a labeled set, whole or its tiny claims."""

    labeled_set: LabeledSet
    tiny: bool
    claim_agents: int = Field(ge=FEWEST_CLAIM_AGENTS, le=MOST_CLAIM_AGENTS)


class RunClaim(BaseModel):
    """One of a run's claims: where it stands, its Decision if any, and its model
    cost and time in the run."""

    claim_id: str
    source_claim_id: str | None
    place: Place
    decision: DecisionKind | None
    payout: float | None
    cost: float
    seconds: float


class HeldPayout(BaseModel):
    """A Payment waiting for a handler's sign-off."""

    claim_id: str
    payout: float


class DispatchSummary(BaseModel):
    """What a dispatch left, built from records with no model."""

    approved: int
    declined: int
    referred: int
    waiting_for_sign_off: list[HeldPayout]
    left_for_handler: list[str]
    for_next_dispatch: list[str]


class ScoredClaim(RunClaim):
    """An evaluation copy beside the handler's decision on its original."""

    handler_decision: DecisionKind
    handler_payout: float
    right: bool
    mistake_cost: float


class Measures(BaseModel):
    """An evaluation's scores against the handlers' decisions."""

    decision_accuracy: float
    accuracy: float
    cost_of_mistakes: float
    straight_through: float
    model_cost_per_claim: float
    seconds_per_claim: float
    run_seconds: float


class Run(BaseModel):
    """One dispatch or evaluation, and where it stands."""

    run_id: int
    kind: RunKind
    status: RunStatus
    started_by_name: str
    claim_agents: int
    route: Route | None
    requested_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    labeled_set: LabeledSet | None
    tiny: bool | None
    summary: DispatchSummary | None
    measures: Measures | None


class ApprovalLimitRequest(BaseModel):
    """A new approval limit."""

    # At least a cent, so nothing that rounds to $0.00 gets in
    approval_limit: Dollars = Field(ge=0.01)


class SettingChange(BaseModel):
    """One change to a setting: its value, who made it (none for the seed) and when."""

    value: float
    changed_by_name: str | None
    changed_at: datetime


class Settings(BaseModel):
    """The platform's settings: the approval limit in force and its changes, newest
    first."""

    approval_limit: float
    changes: list[SettingChange]


class QueueClaim(BaseModel):
    """A claim in the queue and where it stands."""

    claim_id: str
    submitted_on: date
    claim_type: str
    amount_claimed: float
    place: Place
    decision: DecisionKind | None
    payout: float | None


class CurrentRun(BaseModel):
    """The latest run, if any, and the agent worker's state."""

    run: Run | None
    worker: WorkerStatus


class DispatchPage(BaseModel):
    """A dispatch with its claims, its model cost and its time."""

    run: Run
    claims: list[RunClaim]
    cost: float
    seconds: float


class EvaluationPage(BaseModel):
    """An evaluation with each copy beside the handler's decision on its original."""

    run: Run
    claims: list[ScoredClaim]
    cost: float
    seconds: float


class ContextFile(BaseModel):
    """A context-layer file the agent looked something up in, with its source and
    each lookup that found it."""

    file: str
    system: str
    owner: str
    reviewed: str
    found_by: list[str]


class AttemptPage(Attempt):
    """An attempt as the claim page shows it: how it ended, its time and its steps."""

    seconds: float
    steps: list[Step]


class ClaimPage(Claim):
    """A claim in full: its place, its attempts with their steps, and everything the
    agent looked up. A copy also names its original and its evaluation."""

    place: Place
    source_claim_id: str | None
    run_id: int | None
    attempts: list[AttemptPage]
    context_used: list[ContextFile]
