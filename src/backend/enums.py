"""The glossary's fixed sets of values, as stored in the tables and shown by the API."""

from enum import StrEnum

# How many claim agents a run may work at once
FEWEST_CLAIM_AGENTS, MOST_CLAIM_AGENTS = 1, 25


class LabeledSet(StrEnum):
    """A fixed group of claims with our handlers' decisions on them."""

    A = "A"
    B = "B"
    SECURITY = "security"


class Place(StrEnum):
    """Where a claim stands, derived from its attempts, Decision and Payment."""

    WAITING = "waiting"
    IN_PROGRESS = "in_progress"
    WAITING_FOR_SIGN_OFF = "waiting_for_sign_off"
    DECIDED = "decided"
    LEFT_FOR_HANDLER = "left_for_handler"


class AttemptState(StrEnum):
    """How an attempt stands: unclosed while it may carry on, then decided or failed."""

    UNCLOSED = "unclosed"
    DECIDED = "decided"
    FAILED = "failed"


class DecisionKind(StrEnum):
    """The three decisions a claim can end in."""

    APPROVE = "approve"
    DECLINE = "decline"
    REFER = "refer"


class PaymentState(StrEnum):
    """A Payment starts pending, then is paid, or held for a handler's sign-off."""

    PENDING = "pending"
    PAID = "paid"
    HELD = "held"


class RunKind(StrEnum):
    """A run works the queue, or evaluation copies of a labeled set."""

    DISPATCH = "dispatch"
    EVALUATION = "evaluation"


class RunStatus(StrEnum):
    """A run is requested, running once the worker takes it, then finished or
    stopped."""

    REQUESTED = "requested"
    RUNNING = "running"
    FINISHED = "finished"
    STOPPED = "stopped"


class Route(StrEnum):
    """How the claim agent's calls reach the app and the context layer."""

    GATEWAY = "gateway"
    DIRECT = "direct"


class StepKind(StrEnum):
    """What a step on an attempt was, as a handler sees it."""

    SECURITY_CHECK = "security_check"
    TOOL_CALL = "tool_call"
    LOOKUP = "lookup"
    MEMORY_SEARCH = "memory_search"
    MEMORY_SAVE = "memory_save"
    REFUSAL = "refusal"
    PAYMENT_HELD = "payment_held"
    ATTEMPT_FAILED = "attempt_failed"
