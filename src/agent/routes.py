"""What the claim agent's routes share: the targets its calls go to, and the direct
route, which calls the app over HTTP and the context layer and memory in-process."""

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from langgraph.store.base import BaseStore

from agent.app import App
from context_layer.tools import LOOKUPS
from memory_store import store as memory


class Target(StrEnum):
    """Where an operation is."""

    APP = "app"
    CONTEXT = "context"
    MEMORY = "memory"


@runtime_checkable
class Route(Protocol):
    """How the claim agent's tools and its payment reach the app, the context layer
    and memory."""

    def call(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one operation and return its answer, parsed from its JSON."""
        ...

    def name(self, target: Target, operation: str) -> str:
        """Name a call to the operation as this route names it."""
        ...


class Direct:
    """The app's operations over HTTP with the agent key, and the context layer's and
    memory's in-process, each called by its own name."""

    def __init__(self, app: App, store: BaseStore | None) -> None:
        self.app = app
        self.store = store

    def name(self, target: Target, operation: str) -> str:
        return operation

    def call(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        if target == Target.APP:
            return self.app.call(operation, inputs)
        if target == Target.CONTEXT:
            return LOOKUPS[operation](**inputs).model_dump(mode="json")
        found = memory.search(self.store, **inputs)  # ty: ignore[invalid-argument-type]
        return [each.model_dump() for each in found]
