"""The shapes the `/api` router takes and answers with, for the handler pages."""

from datetime import datetime

from pydantic import BaseModel, Field

from backend.enums import (
    FEWEST_CLAIM_AGENTS,
    MOST_CLAIM_AGENTS,
    LabeledSet,
    Route,
    RunKind,
    RunStatus,
)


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


class Run(BaseModel):
    """One dispatch or evaluation, and where it stands."""

    run_id: int
    kind: RunKind
    status: RunStatus
    started_by: str
    claim_agents: int
    route: Route | None
    requested_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    labeled_set: LabeledSet | None
    tiny: bool | None
