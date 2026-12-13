"""Recording the steps a handler sees, as the harness sends them."""

import logging
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx

from agent.app import App, AppError, AppRateLimited

log = logging.getLogger(__name__)

TRIES = 2


def step_id(thread_id: str, key: str) -> str:
    """A step's id, made from the claim's thread and a key the checkpoint saves, such
    as a tool call's id, so a resumed attempt makes the same ids and the app ignores
    the repeats."""
    return f"{thread_id}:{key}"


@dataclass
class Step:
    """One step as the harness sends it: what it was, one line of what happened, the
    files a lookup came from, and a tool's result or error."""

    kind: str
    line: str
    sources: list[dict[str, Any]] = field(default_factory=list)
    result: str | None = None
    error: str | None = None


class StepRecorder:
    """Posts one claim's steps. A post that fails is tried once more, then logged:
    losing a step never stops a claim. A throttled post has already been waited
    out by the app's client, so it is logged at once."""

    def __init__(self, app: App, claim_id: str, thread_id: str) -> None:
        self.app = app
        self.claim_id = claim_id
        self.thread_id = thread_id

    def record(self, key: str, step: Step) -> None:
        """Record a step on the claim, keyed by something the checkpoint saves."""
        body = {"step_id": step_id(self.thread_id, key), **asdict(step)}
        for attempt in range(TRIES):
            try:
                self.app.record_step(self.claim_id, body)
            except (AppError, httpx.TransportError) as failure:
                if attempt == TRIES - 1 or isinstance(failure, AppRateLimited):
                    log.warning("%s  step not recorded: %s", self.claim_id, failure)
                    return
            else:
                return
