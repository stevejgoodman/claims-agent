"""The claim agent's tools: local wrappers over its route, the context and state they
read, and how each call is recorded as a step. The harness fills in the claim, the
customer and who decides from the context, so the model never supplies them."""

import json
import operator
from dataclasses import dataclass
from http import HTTPStatus
from typing import Annotated, Any, Literal, TypedDict

from langchain.tools import BaseTool, ToolException, ToolRuntime, tool
from langchain_core.messages import AnyMessage, ToolMessage
from langgraph.graph import StateGraph
from langgraph.graph.message import add_messages
from langgraph.store.base import BaseStore
from langgraph.types import Command
from pydantic import BaseModel, Field

from agent.app import App, AppError
from agent.json_text import as_json
from agent.routes import GatewayRefused, Route, Target, TargetError
from agent.steps import Step, StepRecorder
from agent.tracing import step_span
from context_layer.files import DocumentName, PlanName, RecordName, Refused
from insureco.lambda_target import Query

Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]

# The app's answers that go back to the model as a tool message
TO_THE_MODEL = {
    HTTPStatus.FORBIDDEN,
    HTTPStatus.NOT_FOUND,
    HTTPStatus.CONFLICT,
    HTTPStatus.UNPROCESSABLE_ENTITY,
}
KINDS = {
    Target.APP: "tool_call",
    Target.CONTEXT: "lookup",
    Target.MEMORY: "memory_search",
}
REFUSAL = "refusal"
REFUSED_BY_THE_APP = "refused by the app"
REFUSED_BY_THE_GATEWAY = "refused by the Gateway"


@dataclass
class ClaimContext:
    """The claim a claim agent is working on, its customer, whether it is in an
    evaluation, the route its tools take, who its decisions are made by, and where
    its steps are recorded."""

    claim_id: str
    customer_id: str
    evaluation: bool
    route: Route
    decided_by: str
    recorder: StepRecorder
    app: App
    store: BaseStore | None


def keep_last(_: Any, new: Any) -> Any:
    """Keep the newest value."""
    return new


class ClaimState(TypedDict):
    """What the claim graph keeps for one claim, saved after every step: the claim
    as read, the security check's result and the Decision as the app recorded it,
    each empty until then, the Payment's state once paid or held, and the count of
    model calls."""

    messages: Annotated[list[AnyMessage], add_messages]
    model_calls: Annotated[int, operator.add]
    claim: Annotated[dict[str, Any], keep_last]
    security_check: Annotated[dict[str, Any], keep_last]
    decision: Annotated[dict[str, Any], keep_last]
    payment: Annotated[str, keep_last]


def claim_state_graph() -> StateGraph[Any, Any, Any, Any]:
    """A graph builder over a claim's state and context."""
    return StateGraph(ClaimState, context_schema=ClaimContext)  # ty: ignore[invalid-argument-type]


class PayoutLine(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        description=(
            "The total claimed for the line in US dollars, before any limits. "
            "For several items, the total for all of them"
        )
    )
    quantity: int = Field(
        ge=1,
        description=(
            "How many separate items the line holds, such as 3 for three shirts. "
            "A pair or a set is one item. 1 for an expense"
        ),
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "item: a belonging, or a pair or set that counts as one item. "
            "electronics: only a phone, tablet, laptop, camera or its lens, "
            "e-reader or smartwatch; any other device is an item. "
            "cash: cash that was lost or stolen. "
            "expense: any other cost with a receipt, such as a medical bill, a meal, "
            "a taxi, a fee or a prepaid trip cost. "
            "hotel: a hotel during a trip delay. "
            "meals_without_receipts: meals during a trip delay with no receipts."
        )
    )
    nights: int = Field(ge=0, description="For a hotel, the number of nights; else 0")
    hours: float = Field(
        ge=0, description="For meals without receipts, the delay in hours; else 0"
    )


def tool_error(error: Exception) -> str:
    """A tool's refusal or invalid inputs, as the model reads it; any other error is
    raised."""
    if isinstance(error, ToolException):
        return str(error)
    raise error


def arguments(inputs: dict[str, Any]) -> str:
    """A call's arguments for a step's line, leaving out the claim."""
    shown = {key: value for key, value in inputs.items() if key != "claim_id"}
    return ", ".join(f"{key}={json.dumps(value)}" for key, value in shown.items())


def record_gateway_refusal(
    context: "ClaimContext", key: str, name: str, refused: GatewayRefused
) -> None:
    """Record a call the Gateway's Policy refused as a refusal step labelled as the
    Gateway's."""
    shown = f"{name} {REFUSED_BY_THE_GATEWAY}: {refused.detail}"
    with step_span(REFUSAL, source="gateway", operation=name):
        context.recorder.record(key, Step(REFUSAL, shown, error=refused.detail))


def perform(
    runtime: ToolRuntime[ClaimContext],
    target: Target,
    operation: str,
    inputs: dict[str, Any],
) -> Any:
    """Make one call on the route and record it as a step. An answer the model should
    read, such as a refusal, is raised as a ToolException with the app's own
    sentence, or the Gateway's when its Policy refuses; any other failure is raised
    as it is."""
    context = runtime.context
    name = context.route.name(target, operation)
    line = f"{name}({arguments(inputs)})"
    key = str(runtime.tool_call_id)
    try:
        with step_span(KINDS[target], operation=name) as span:
            answer = context.route.call(target, operation, inputs)
            for source in answer.get("sources", []) if isinstance(answer, dict) else []:
                span.set_attribute("insureco.file", source["file"])
                span.set_attribute("insureco.system", source["system"])
                span.set_attribute("insureco.owner", source["owner"])
                span.set_attribute("insureco.reviewed", source["reviewed"])
    except AppError as error:
        if error.run_stopped or error.status not in TO_THE_MODEL:
            raise
        refused = error.status == HTTPStatus.FORBIDDEN
        kind = REFUSAL if refused else KINDS[target]
        shown = f"{name} {REFUSED_BY_THE_APP}: {error.detail}" if refused else line
        if refused:
            with step_span(REFUSAL, source="app", operation=name):
                context.recorder.record(key, Step(kind, shown, error=error.detail))
        else:
            context.recorder.record(key, Step(kind, shown, error=error.detail))
        raise ToolException(error.detail) from error
    except GatewayRefused as error:
        record_gateway_refusal(context, key, name, error)
        raise ToolException(f"Refused by the Gateway: {error.detail}") from error
    except (Refused, TargetError) as error:
        context.recorder.record(key, Step(KINDS[target], line, error=str(error)))
        raise ToolException(str(error)) from error
    sources = answer.get("sources") if isinstance(answer, dict) else None
    step = Step(KINDS[target], line, sources or [], as_json(answer))
    context.recorder.record(key, step)
    return answer


def on_app(runtime: ToolRuntime[ClaimContext], operation: str, **inputs: Any) -> Any:
    """Call one of the app's operations on the claim, as its tool."""
    inputs["claim_id"] = runtime.context.claim_id
    return perform(runtime, Target.APP, operation, inputs)


def on_context(
    runtime: ToolRuntime[ClaimContext], operation: str, **inputs: Any
) -> str:
    """Call one of the context layer's lookups, as its tool."""
    return as_json(perform(runtime, Target.CONTEXT, operation, inputs))


@tool
def get_claim(runtime: ToolRuntime[ClaimContext]) -> str:
    """Get your claim in full: the story, the items claimed and the documents."""
    return as_json(on_app(runtime, "get_claim"))


@tool
def get_policy(runtime: ToolRuntime[ClaimContext]) -> str:
    """Get your claim's policy: the plan, add-ons, purchase date, trip and travelers."""
    return as_json(on_app(runtime, "get_policy"))


@tool
def get_claim_history(runtime: ToolRuntime[ClaimContext]) -> str:
    """Get your customer's earlier claims, with the outcome and the amount paid."""
    return as_json(on_app(runtime, "get_claim_history"))


@tool
def calculate_payout(
    benefit: Annotated[Benefit, "The benefit the claim is paid under"],
    lines: Annotated[
        list[PayoutLine],
        "The covered items and expenses, one for each line of the claim, with any "
        "excluded ones left out",
    ],
    paid_by_others: Annotated[
        float, "What a carrier, hotel or anyone else has paid or refunded, or 0"
    ],
    runtime: ToolRuntime[ClaimContext],
) -> str:
    """Work out the payout on your claim with InsureCo's payout rules."""
    answer = on_app(
        runtime,
        "calculate_payout",
        benefit=benefit,
        lines=[line.model_dump() for line in lines],
        paid_by_others=paid_by_others,
    )
    return as_json(answer)


@tool
def record_decision(
    decision: Literal["approve", "decline", "refer"],
    payout: Annotated[float, "In US dollars, and 0 for a decline or a referral"],
    section: Annotated[str, "The sections of the wording and the manual relied on"],
    reason: Annotated[str, "Two or three plain sentences for a colleague"],
    runtime: ToolRuntime[ClaimContext],
) -> Command:
    """Record the decision on your claim, once, which ends your work on it."""
    claim = on_app(
        runtime,
        "record_decision",
        decision=decision,
        payout=payout,
        section=section,
        reason=reason,
        decided_by=runtime.context.decided_by,
    )
    message = ToolMessage(as_json(claim), tool_call_id=runtime.tool_call_id)
    return Command(update={"messages": [message], "decision": claim["decision"]})


@tool
def lookup_term(term: str, runtime: ToolRuntime[ClaimContext]) -> str:
    """Look up a term the policy wording defines: its definition and sections."""
    return on_context(runtime, "lookup_term", term=term)


@tool
def describe_fields(record: RecordName, runtime: ToolRuntime[ClaimContext]) -> str:
    """Describe a record you read and the meaning of each of its fields."""
    return on_context(runtime, "describe_fields", record=record)


@tool
def get_plan(plan: PlanName, runtime: ToolRuntime[ClaimContext]) -> str:
    """Get a plan's limits, waiting periods, deductible and the add-ons."""
    return on_context(runtime, "get_plan", plan=plan)


@tool
def get_claim_rules(runtime: ToolRuntime[ClaimContext]) -> str:
    """Get the rules claims operations applies to every claim."""
    return on_context(runtime, "get_claim_rules")


@tool
def search_reference_data(query: Query, runtime: ToolRuntime[ClaimContext]) -> str:
    """Find outside facts, such as storms, strikes and prices, with every word."""
    return on_context(runtime, "search_reference_data", query=query)


@tool
def search_documents(query: Query, runtime: ToolRuntime[ClaimContext]) -> str:
    """Find the sections of the wording and the manual containing every word."""
    return on_context(runtime, "search_documents", query=query)


@tool
def read_section(
    document: DocumentName, number: int, runtime: ToolRuntime[ClaimContext]
) -> str:
    """Read one section of the policy wording or the claims manual in full."""
    return on_context(runtime, "read_section", document=document, number=number)


@tool
def search_memory(query: Query, runtime: ToolRuntime[ClaimContext]) -> str:
    """Search what we remember about this claim's customer from their earlier claims."""
    context = runtime.context
    inputs = {
        "customer_id": context.customer_id,
        "claim_id": context.claim_id,
        "query": query,
    }
    return as_json(perform(runtime, Target.MEMORY, "search_memory", inputs))


APP_TOOLS = [
    get_claim,
    get_policy,
    get_claim_history,
    calculate_payout,
    record_decision,
]
CONTEXT_TOOLS = [
    lookup_term,
    describe_fields,
    get_plan,
    get_claim_rules,
    search_reference_data,
    search_documents,
    read_section,
]


def claim_tools(evaluation: bool) -> list[BaseTool]:
    """The claim agent's tools, with a search of its memory outside evaluations."""
    tools = [*APP_TOOLS, *CONTEXT_TOOLS]
    return tools if evaluation else [*tools, search_memory]
