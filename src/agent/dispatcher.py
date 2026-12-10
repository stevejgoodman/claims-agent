"""The dispatcher: a LangGraph graph with no model that works a run, handing each of
its claims to a claim agent of its own, up to the run's claim-agent count at once."""

import logging
import operator
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import ExecutionInfo, Runtime
from langgraph.types import RetryPolicy, Send

from agent.app import App, AppError
from agent.harness import TRANSIENT, Outcome

log = logging.getLogger(__name__)

LIST_CLAIMS = "list_claims"
WORK_CLAIM = "work_claim"
FINISH_RUN = "finish_run"
EVALUATION = "evaluation"
TRIES = 2
LEFT = {"dispatch": "left for the next dispatch", "evaluation": "left in progress"}

# A rate limit or a timeout waits about 10 seconds, then about 20, on top of the model
# client's own retries, and carries the claim on from its last saved step.
RETRY = RetryPolicy(max_attempts=3, initial_interval=10, retry_on=TRANSIENT)

# Works one claim: its id, its run (none for a named claim) and whether the run is
# an evaluation, and how it ended.
Work = Callable[[str, int | None, bool], Outcome]


class Dispatch(TypedDict):
    """What the dispatcher keeps for one run: its claims, and a report line for each,
    added together as the claim agents finish."""

    claims: list[str]
    reports: Annotated[list[str], operator.add]


class ClaimToWork(TypedDict):
    """What the dispatcher sends a claim agent: the claim it works."""

    claim_id: str


@dataclass
class DispatchContext:
    """The run being worked, how to work one of its claims, and the app."""

    run: dict[str, Any]
    work: Work
    app: App
    retry: RetryPolicy
    failures: dict[str, int] = field(default_factory=dict)


def list_claims(state: Dispatch, runtime: Runtime[DispatchContext]) -> dict[str, Any]:
    """The run's claims, in the order the app chose them."""
    return {"claims": runtime.context.run["claim_ids"]}


def fan_out(state: Dispatch) -> list[Send] | str:
    """Send each claim to a claim agent of its own, or finish a run with none."""
    sends = [Send(WORK_CLAIM, ClaimToWork(claim_id=c)) for c in state["claims"]]
    return sends or FINISH_RUN


def hand_over(claim_id: str, context: DispatchContext) -> str:
    """Hand a claim to a claim agent, and once more from the start if its first
    attempt failed. A second failure leaves it for a handler, however many times a
    rate limit sends the claim back through here."""
    run = context.run
    evaluation = run["kind"] == EVALUATION
    while True:
        outcome = context.work(claim_id, run["run_id"], evaluation)
        if not outcome.failed:
            return outcome.line
        context.failures[claim_id] = context.failures.get(claim_id, 0) + 1
        if context.failures[claim_id] >= TRIES:
            return outcome.line


def work_claim(state: ClaimToWork, runtime: Runtime[DispatchContext]) -> dict[str, Any]:
    """Work one claim. A rate limit or a timeout goes to the RetryPolicy, which waits
    and carries the claim on, until the last try leaves it in progress. No error
    stops the run."""
    claim_id, context = state["claim_id"], runtime.context
    try:
        report = hand_over(claim_id, context)
    except Exception as error:
        info = cast(ExecutionInfo, runtime.execution_info)
        if (
            isinstance(error, TRANSIENT)
            and info.node_attempt < context.retry.max_attempts
        ):
            raise
        left = LEFT[context.run["kind"]]
        report = f"{claim_id}  {left}: {error}"
        log.warning(report)
    return {"reports": [report]}


def finish_run(state: Dispatch, runtime: Runtime[DispatchContext]) -> None:
    """Finish the run once every claim has come back."""
    try:
        runtime.context.app.finish_run(runtime.context.run["run_id"])
    except AppError as error:
        log.warning("Run %s not finished: %s", runtime.context.run["run_id"], error)


def dispatcher(retry: RetryPolicy = RETRY) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the dispatcher's graph."""
    builder = StateGraph(Dispatch, context_schema=DispatchContext)  # ty: ignore[invalid-argument-type]
    builder.add_node(LIST_CLAIMS, list_claims)
    builder.add_node(WORK_CLAIM, work_claim, retry_policy=retry)
    builder.add_node(FINISH_RUN, finish_run)
    builder.add_edge(START, LIST_CLAIMS)
    builder.add_conditional_edges(LIST_CLAIMS, fan_out, [WORK_CLAIM, FINISH_RUN])
    builder.add_edge(WORK_CLAIM, FINISH_RUN)
    builder.add_edge(FINISH_RUN, END)
    return builder.compile()


def work_run(
    run: dict[str, Any], work: Work, app: App, retry: RetryPolicy = RETRY
) -> list[str]:
    """Work a dispatch or an evaluation with up to its claim-agent count at once,
    finish it, and return each claim's report line."""
    context = DispatchContext(run, work, app, retry)
    config: RunnableConfig = {"max_concurrency": run["claim_agents"]}
    state = dispatcher(retry).invoke(
        {"claims": [], "reports": []}, config, context=context
    )
    return state["reports"]
