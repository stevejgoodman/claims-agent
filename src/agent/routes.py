"""What the claim agent's routes share: the targets its calls go to, how a call can
fail on the way, and the direct route, which calls the app over HTTP and the context
layer and memory in-process."""

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from langgraph.store.base import BaseStore

from agent.app import App
from context_layer.tools import LOOKUPS
from insureco.names import APP_TARGET, CONTEXT_TARGET, DIRECT, MEMORY_TARGET
from memory_store import store as memory


class Target(StrEnum):
    """Where an operation is, named as the Gateway names its targets."""

    APP = APP_TARGET
    CONTEXT = CONTEXT_TARGET
    MEMORY = MEMORY_TARGET


# The payment the harness makes on the route itself after an approval, beside
# the security check's get_claim and a referral's record_decision.
PAY_CLAIM = "pay_claim"
# The Payment's states the graph keeps: held over the limit, or left pending when
# the Gateway refuses it.
HELD, PENDING = "held", "pending"


class GatewayRefused(Exception):
    """The Gateway's Policy refused the call: its own sentence."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class GatewayFailed(Exception):
    """The Gateway couldn't be reached, or refused the agent's token twice. It
    fails the attempt: it is never transient."""


class TargetError(Exception):
    """A target answered the call with an error that isn't the app's, such as the
    Gateway's own check of the inputs or a Lambda's refusal: its words, for the
    model to read."""


@runtime_checkable
class Route(Protocol):
    """How the claim agent's tools and its payment reach the app, the context layer
    and memory."""

    kind: str

    def for_claim(self, claim_id: str, customer_id: str, thread: str) -> "Route":
        """The route one attempt on a claim takes, named by its checkpoint
        thread."""
        ...

    def call(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one operation and return its answer, parsed from its JSON."""
        ...

    def name(self, target: Target, operation: str) -> str:
        """Name a call to the operation as this route names it."""
        ...


class Direct:
    """The app's operations over HTTP with the agent key, and the context layer's and
    memory's in-process, each called by its own name."""

    kind = DIRECT

    def __init__(self, app: App, store: BaseStore | None) -> None:
        self.app = app
        self.store = store

    def for_claim(self, claim_id: str, customer_id: str, thread: str) -> "Direct":
        """The direct route is the same for every attempt."""
        return self

    def name(self, target: Target, operation: str) -> str:
        return operation

    def call(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        if target == Target.APP:
            return self.app.call(operation, inputs)
        if target == Target.CONTEXT:
            return LOOKUPS[operation](**inputs).model_dump(mode="json")
        found = memory.search(self.store, **inputs)  # ty: ignore[invalid-argument-type]
        return [each.model_dump() for each in found]
