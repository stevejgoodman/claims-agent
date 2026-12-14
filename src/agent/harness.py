"""Works one claim: opens or resumes its attempt, runs its graph on the attempt's
thread, and settles how it ended."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import openai
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.language_models import BaseChatModel
from langchain_core.runnables import RunnableConfig

from agent.app import App, AppError, AppRateLimited
from agent.claim_graph import TOOLS, begin, claim_graph
from agent.configuration import INSTRUCTIONS, agent_version, decided_by
from agent.persistence import Persistence
from agent.routes import HELD, PENDING, Direct, Route
from agent.steps import Step, StepRecorder
from agent.tools import ClaimContext
from agent.tracing import claim_span

log = logging.getLogger(__name__)

# Errors that pass with time: the claim is left in progress, with its progress saved,
# to carry on later.
TRANSIENT = (
    AppRateLimited,
    ModelRateLimitError,
    ModelTimeoutError,
    openai.RateLimitError,
    openai.APITimeoutError,
    openai.APIConnectionError,
    httpx.TransportError,
)
NO_DECISION = "The agent finished without recording a decision"
FAILED_KEY = "failed"
STOPPED = "stopped"
SERVER_ERROR = httpx.codes.INTERNAL_SERVER_ERROR


@dataclass
class Outcome:
    """How one claim's work ended: a line saying so, and whether the attempt failed."""

    line: str
    failed: bool = False


def thread_of(attempt: Mapping[str, Any]) -> str:
    """The thread an attempt's graph checkpoints to. Its start time keeps it apart
    from an attempt with the same id in a database dropped and seeded since. The time
    is in UTC, so the database session's timezone can't move a resumed attempt onto
    a new thread."""
    started = datetime.fromisoformat(attempt["started_at"]).astimezone(UTC)
    return (
        f"{attempt['claim_id']}/attempt-{attempt['attempt_id']}-{started.isoformat()}"
    )


def report(claim_id: str, decision: dict, payment: str) -> str:
    """Say in one line how a decided claim ended: its Decision and payout."""
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if payment == HELD:
        return f"{line}, waiting for sign-off"
    if payment == PENDING:
        return f"{line}, its payment refused by the Gateway"
    return line


@dataclass
class Models:
    """The claim agent's model and the security check's."""

    claim_agent: BaseChatModel
    security_check: BaseChatModel


class Harness:
    """What works claims: the app, where the agent keeps its work, and its models."""

    def __init__(
        self, app: App, kept: Persistence, models: Models, route: Route | None = None
    ) -> None:
        self.app = app
        self.saver = kept.saver
        self.store = kept.store
        self.models = models
        self.route = route or Direct(app, kept.store)

    def work(self, claim_id: str, run_id: int | None, evaluation: bool) -> Outcome:
        """Work one claim from a clean start, or carry on its unclosed attempt, and
        say how it ended. A transient error is raised again, leaving the attempt
        unclosed with its progress saved."""
        with claim_span(claim_id) as trace_id:
            return self.work_traced(claim_id, run_id, evaluation, trace_id)

    def work_traced(
        self, claim_id: str, run_id: int | None, evaluation: bool, trace_id: str
    ) -> Outcome:
        """Work the claim under its trace."""
        try:
            attempt = self.app.start_claim(claim_id, agent_version(), trace_id, run_id)
            thread = thread_of(attempt)
            context = self.context_for(claim_id, thread, evaluation)
        except TRANSIENT:
            raise
        except AppError as refused:
            if refused.run_stopped or refused.status >= SERVER_ERROR:
                raise
            return Outcome(f"{claim_id}  not worked: {refused.detail}")
        graph = claim_graph(
            self.models.claim_agent,
            self.models.security_check,
            self.saver,
            INSTRUCTIONS,
            evaluation,
        )
        config: RunnableConfig = {
            "configurable": {"thread_id": thread},
            "max_concurrency": 1,
        }
        fresh = graph.get_state(config).created_at is None
        error = self.run(graph, begin(claim_id) if fresh else None, config, context)
        if error is STOPPED:
            return Outcome(f"{claim_id}  stopped with its run, left in progress")
        return self.settle(claim_id, graph, config, context, error)

    def run(self, graph, start, config, context) -> str | None:
        """Run the graph on the attempt's thread, saving each step, and say what went
        wrong, if anything. A transient error is raised again."""
        try:
            graph.invoke(start, config, context=context, durability="sync")
        except TRANSIENT:
            raise
        except AppError as failure:
            return STOPPED if failure.run_stopped else str(failure)
        except Exception as failure:  # a claim that fails must not stop the run
            return str(failure) or repr(failure)
        return None

    def context_for(self, claim_id: str, thread: str, evaluation: bool) -> ClaimContext:
        """What the claim agent knows of the claim it works on."""
        claim = self.app.call("get_claim", {"claim_id": claim_id})
        return ClaimContext(
            claim_id=claim_id,
            customer_id=claim["customer_id"],
            evaluation=evaluation,
            route=self.route.for_claim(claim_id, claim["customer_id"]),
            decided_by=decided_by(),
            recorder=StepRecorder(self.app, claim_id, thread),
            app=self.app,
            store=self.store,
        )

    def settle(self, claim_id, graph, config, context, error: str | None) -> Outcome:
        """Report how a claim ended. A Decision the app holds but the graph didn't
        see, because the worker stopped between the two, is picked up and carried
        on to its payment. Otherwise an attempt that ended without a Decision fails.
        An error after the Decision is logged, and the claim keeps its Decision."""
        values = graph.get_state(config).values
        if not values.get("decision") and self.pick_up(graph, config, context):
            self.run(graph, None, config, context)
            values = graph.get_state(config).values
        decision = values.get("decision")
        if decision:
            if error:
                log.warning("%s  %s", claim_id, error)
            return Outcome(report(claim_id, decision, values.get("payment", "")))
        reason = error or NO_DECISION
        failure = Step("attempt_failed", reason, error=reason)
        context.recorder.record(FAILED_KEY, failure)
        try:
            self.app.fail_claim(claim_id, reason)
        except TRANSIENT:
            raise
        except AppError as closed:
            return Outcome(f"{claim_id}  already closed: {closed.detail}")
        return Outcome(f"{claim_id}  failed: {reason}", failed=True)

    def pick_up(self, graph, config, context) -> bool:
        """Put a Decision the app holds into the graph's state, as if the tools had
        just recorded it, and say whether there was one."""
        try:
            claim = self.app.call("get_claim", {"claim_id": context.claim_id})
        except TRANSIENT:
            raise
        except AppError:
            return False
        if not claim["decision"]:
            return False
        update = {"decision": claim["decision"], "claim": claim}
        graph.update_state(config, update, as_node=TOOLS)
        return True
