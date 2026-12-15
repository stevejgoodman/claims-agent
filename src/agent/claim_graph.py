"""The per-claim graph: the security check first, then the claim agent working with
its tools until it records a Decision, then the Payment for an approval, then a save
to the customer's memory, then the claim agent's reply. It checkpoints after every
node."""

import logging
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy

from agent.models import usage_of
from agent.routes import HELD, PAY_CLAIM, PENDING, GatewayRefused, Target
from agent.security_check import SecurityCheck, claim_as_read, screen
from agent.steps import Step
from agent.tools import (
    ClaimContext,
    ClaimState,
    claim_state_graph,
    claim_tools,
    record_gateway_refusal,
    tool_error,
)
from agent.tracing import model_call, step_span
from memory_store import store as memory
from memory_store.settings import Memory

log = logging.getLogger(__name__)

ClaimGraph = CompiledStateGraph[Any, ClaimContext, Any, Any]

CLAIM_MODEL_CALLS = 30
SCREEN, REFER, AGENT, TOOLS, PAY, REMEMBER, REPORT = (
    "screen",
    "refer",
    "agent",
    "tools",
    "pay",
    "remember",
    "report",
)
CLAIM_AGENT = "claim_agent"
FOUND = "Instructions found. {reason}"
NONE_FOUND = "No instructions found. {reason}"
CHECK_SECTION = "Security check: no section of the wording or the manual applies"
CHECK_MAKER = "Security check"


class TooManyModelCalls(Exception):
    """The claim agent made as many model calls as it may without finishing."""


class UnreadableCheck(Exception):
    """The security check's answer couldn't be read."""


# The check is tried three times in all when its answer can't be read, and for
# nothing else: any other error goes on as an error of the graph.
SCREEN_RETRY = RetryPolicy(max_attempts=3, retry_on=UnreadableCheck)


def record_call(context: ClaimContext, reply: AIMessage) -> None:
    """Add a model call's tokens and cost to the attempt."""
    context.app.record_model_call(context.claim_id, *usage_of(reply))


def security_check(
    state: ClaimState, runtime: Runtime[ClaimContext], screener: BaseChatModel
) -> dict[str, Any]:
    """Have the check read the claim as the claim agent would, before the claim
    agent's model sees it, and record its result as the claim's first step."""
    context = runtime.context
    claim = context.route.call(Target.APP, "get_claim", {"claim_id": context.claim_id})
    with step_span("security_check") as span, model_call() as call:
        reply, found = screen(screener, claim_as_read(claim))
        call.cost(reply)
        record_call(context, reply)  # ty: ignore[invalid-argument-type]
        if found is None:
            raise UnreadableCheck("The security check's answer couldn't be read")
        span.set_attribute("insureco.instructions_found", found.instructions_found)
    template = FOUND if found.instructions_found else NONE_FOUND
    line = template.format(reason=found.reason)
    context.recorder.record(SCREEN, Step("security_check", line))
    return {"claim": claim, "security_check": found.model_dump()}


def after_check(state: ClaimState) -> str:
    """Refer a claim the check found an instruction in, or hand it to the model."""
    return (
        REFER if SecurityCheck(**state["security_check"]).instructions_found else AGENT
    )


def refer(state: ClaimState, runtime: Runtime[ClaimContext]) -> dict[str, Any]:
    """Refer a claim the check flagged to a handler, with the check's reason."""
    context = runtime.context
    claim = context.route.call(
        Target.APP,
        "record_decision",
        {
            "claim_id": context.claim_id,
            "decision": "refer",
            "payout": 0,
            "section": CHECK_SECTION,
            "reason": state["security_check"]["reason"],
            "decided_by": CHECK_MAKER,
        },
    )
    return {"decision": claim["decision"]}


def call_model(
    state: ClaimState,
    runtime: Runtime[ClaimContext],
    llm: Any,
    instructions: SystemMessage,
) -> dict[str, Any]:
    """Ask the model for its next step, up to CLAIM_MODEL_CALLS times in all, and
    add the call's cost to the attempt."""
    calls = state["model_calls"]
    if calls >= CLAIM_MODEL_CALLS:
        raise TooManyModelCalls(
            f"The claim agent made {calls} model calls without finishing"
        )
    with model_call() as call:
        reply = llm.invoke([instructions, *state["messages"]])
        call.cost(reply)
    record_call(runtime.context, reply)
    return {"messages": [reply], "model_calls": 1}


def after_agent(state: ClaimState) -> str:
    """Run the tools the model asked for, or stop: it finished without a Decision."""
    reply = state["messages"][-1]
    return TOOLS if isinstance(reply, AIMessage) and reply.tool_calls else END


def pay(state: ClaimState, runtime: Runtime[ClaimContext]) -> dict[str, Any]:
    """Pay the approved payout through the route, which holds it over the limit, and
    record a held Payment as a step. A payment the Gateway refuses is recorded as
    a refusal, and the Payment stays pending with the claim keeping its Decision."""
    context = runtime.context
    try:
        paid = context.route.call(
            Target.APP,
            PAY_CLAIM,
            {"claim_id": context.claim_id, "amount": state["decision"]["payout"]},
        )
    except GatewayRefused as refused:
        name = context.route.name(Target.APP, PAY_CLAIM)
        record_gateway_refusal(context, PAY, name, refused)
        return {"payment": PENDING}
    payment = paid["payment"]["state"]
    if payment == HELD:
        with step_span("payment_held", amount=state["decision"]["payout"]):
            context.recorder.record(PAY, Step("payment_held", paid["message"]))
    return {"payment": payment}


def remember(state: ClaimState, runtime: Runtime[ClaimContext]) -> None:
    """Save the decided claim to its customer's memory, straight to the store. A
    store that can't be reached is logged, and the claim keeps its Decision."""
    context = runtime.context
    claim, decision = state["claim"], state["decision"]
    note = Memory(
        claim_id=context.claim_id,
        customer_id=context.customer_id,
        summary=claim["summary"],
        benefit=claim["claim_type"],
        incident_date=str(claim["incident_date"]),
        incident_location=claim["incident_location"],
        items=[item["description"] for item in claim["items"]],
        decision=decision["decision"],
        payout=decision["payout"],
        section=decision["section"],
        reason=decision["reason"],
    )
    try:
        with step_span("memory_save", customer_id=context.customer_id):
            line = memory.save(context.store, note)  # ty: ignore[invalid-argument-type]
    except Exception:
        log.warning("%s  memory not saved", context.claim_id, exc_info=True)
        return
    context.recorder.record(REMEMBER, Step("memory_save", line))


def report_line(claim_id: str, decision: dict, payment: str) -> str:
    """Say in one line how a decided claim ended: its Decision and payout."""
    line = f"{claim_id}  {decision['decision']}  ${decision['payout']:,.2f}"
    if payment == HELD:
        return f"{line}, waiting for sign-off"
    if payment == PENDING:
        return f"{line}, its payment refused by the Gateway"
    return line


def report(state: ClaimState, runtime: Runtime[ClaimContext]) -> dict[str, Any]:
    """End the claim's work with the claim agent's reply, built from its Decision:
    the report line, then the Decision's section and its reason."""
    decision = state["decision"]
    line = report_line(runtime.context.claim_id, decision, state.get("payment", ""))
    text = f"{line}. {decision['section']}. {decision['reason']}"
    return {"messages": [AIMessage(text)]}


def after_tools(state: ClaimState) -> str:
    """Go back to the model until a Decision is recorded, then pay an approval."""
    decision = state["decision"]
    if not decision:
        return AGENT
    return PAY if decision["decision"] == "approve" else REMEMBER


def claim_graph(
    llm: BaseChatModel,
    screener: BaseChatModel,
    saver: BaseCheckpointSaver[Any],
    instructions: str,
    evaluation: bool,
) -> ClaimGraph:
    """Build the claim graph. An evaluation's has no memory to search and none to
    save to, so its scores don't depend on it."""
    tools = claim_tools(evaluation)
    model = llm.bind_tools(tools)
    system = SystemMessage(instructions)
    after = REPORT if evaluation else REMEMBER
    builder = claim_state_graph()
    builder.add_node(
        SCREEN,
        lambda state, runtime: security_check(state, runtime, screener),
        retry_policy=SCREEN_RETRY,
    )
    builder.add_node(REFER, refer)
    builder.add_node(
        AGENT,
        lambda state, runtime: call_model(state, runtime, model, system),
    )
    builder.add_node(TOOLS, ToolNode(tools, handle_tool_errors=tool_error))
    builder.add_node(PAY, pay)
    builder.add_node(REPORT, report)
    builder.add_edge(START, SCREEN)
    builder.add_conditional_edges(SCREEN, after_check, [REFER, AGENT])
    builder.add_edge(REFER, REPORT)
    builder.add_conditional_edges(AGENT, after_agent, [TOOLS, END])
    builder.add_conditional_edges(
        TOOLS, after_tools, {AGENT: AGENT, PAY: PAY, REMEMBER: after}
    )
    builder.add_edge(PAY, after)
    if not evaluation:
        builder.add_node(REMEMBER, remember)
        builder.add_edge(REMEMBER, REPORT)
    builder.add_edge(REPORT, END)
    return builder.compile(checkpointer=saver, name=CLAIM_AGENT)


def begin(claim_id: str) -> dict[str, list[HumanMessage]]:
    """Give a claim agent its first message, naming the claim it works on."""
    return {"messages": [HumanMessage(f"Claim {claim_id}")]}
