"""The shapes the `/agent` router takes and answers with.

No request field is optional, nested models included: the Gateway turns these into
the claim agent's tools, and a tool's inputs are all required.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field

from backend.enums import (
    AttemptState,
    DecisionKind,
    PaymentState,
    Route,
    RunKind,
    StepKind,
)
from backend.money import Dollars
from backend.payout import Benefit, CalculationLine, Line


class ClaimItem(BaseModel):
    """One item or expense the customer claims for."""

    description: str
    category: str
    amount: float


class Document(BaseModel):
    """A supporting document, as text."""

    name: str
    type: str
    content: str


class Decision(BaseModel):
    """The Decision recorded on a claim, meeting claims manual section 14."""

    decision: DecisionKind
    payout: float
    calculation: list[CalculationLine] | None
    section: str
    reason: str
    decided_by: str
    decided_at: datetime
    manual_version: str


class Payment(BaseModel):
    """The money paid on an approved claim, and where it stands."""

    amount: float
    state: PaymentState
    signed_off_by: str | None
    signed_off_at: datetime | None
    paid_at: datetime | None


class Claim(BaseModel):
    """A claim as the customer filed it, with its Decision and Payment if any."""

    claim_id: str
    policy_id: str
    customer_id: str
    claim_type: str
    submitted_on: date
    incident_date: date
    incident_location: str
    summary: str
    story: str
    items: list[ClaimItem]
    documents: list[Document]
    amount_claimed: float
    decision: Decision | None
    payment: Payment | None


class PaidClaim(Claim):
    """A claim after a payment call, with what the call did in a line."""

    message: str


class Trip(BaseModel):
    """The trip a policy covers."""

    destination: str
    departs_on: date
    returns_on: date
    trip_cost: float


class Policy(BaseModel):
    """A customer's travel insurance contract."""

    policy_id: str
    customer_id: str
    plan: str
    purchased_on: date
    sold_through: str
    status: str
    add_ons: list[str]
    trip: Trip
    travelers: list[str]


class EarlierClaim(BaseModel):
    """One of the customer's earlier claims and how it ended."""

    claim_id: str
    filed_on: date
    incident_date: date
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class PayoutRequest(BaseModel):
    """What to work an approval's payout out from."""

    benefit: Benefit = Field(description="The benefit the claim is paid under")
    lines: list[Line] = Field(
        description=(
            "The covered items and expenses, one for each line of the claim, with "
            "any excluded ones left out"
        )
    )
    paid_by_others: Dollars = Field(
        ge=0,
        description=(
            "Anything a carrier, hotel or other party has paid or refunded for the "
            "same loss, or 0"
        ),
    )


class DecisionRequest(BaseModel):
    """A Decision to record on a claim."""

    decision: DecisionKind = Field(description="approve, decline or refer")
    payout: Dollars = Field(
        description=(
            "For an approval, the total of this attempt's latest Calculation; "
            "otherwise 0"
        )
    )
    section: str = Field(description="The section of the policy wording relied on")
    reason: str = Field(description="Two or three sentences explaining the decision")
    decided_by: str = Field(description="Who or what made the decision")


class PaymentRequest(BaseModel):
    """A payment on an approved claim."""

    amount: Dollars = Field(description="The amount to pay, in US dollars")


class StartRequest(BaseModel):
    """What the harness starts or resumes an attempt with."""

    agent_version: str
    trace_id: str
    run_id: int | None = Field(description="The run working the claim, or null")


class NextRunRequest(BaseModel):
    """The agent worker's poll for a run."""

    route: Route = Field(description="The route the worker's runs take")


class NextRun(BaseModel):
    """A run the agent worker has taken, with its claims in the order to work them."""

    run_id: int
    kind: RunKind
    claim_ids: list[str]
    claim_agents: int


class FailRequest(BaseModel):
    """Why an attempt failed."""

    error: str


class ModelCallRequest(BaseModel):
    """One model call's tokens and cost."""

    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0)


class Source(BaseModel):
    """A context-layer file a lookup found, with where it comes from."""

    file: str
    system: str
    owner: str
    reviewed: str


class StepRequest(BaseModel):
    """One step the harness records on an attempt."""

    step_id: str
    kind: StepKind
    line: str
    sources: list[Source]
    result: str | None
    error: str | None


class Attempt(BaseModel):
    """One run of a claim agent at deciding one claim."""

    attempt_id: int
    claim_id: str
    run_id: int | None
    number: int
    state: AttemptState
    error: str | None
    agent_version: str
    trace_id: str
    started_at: datetime
    ended_at: datetime | None
    input_tokens: int
    output_tokens: int
    cost: float
    security_check: str | None


class Step(BaseModel):
    """One step recorded on an attempt."""

    step_id: str
    attempt_id: int
    number: int
    recorded_at: datetime
    kind: StepKind
    line: str
    sources: list[Source]
    result: str | None
    error: str | None
