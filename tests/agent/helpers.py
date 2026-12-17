"""Running tools and reading back what the app recorded, for the agent's tests."""

from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langgraph.graph import START
from langgraph.prebuilt import ToolNode
from sqlalchemy import select

from agent.app import App
from agent.routes import Direct, Route
from agent.steps import StepRecorder
from agent.tools import ClaimContext, claim_state_graph, claim_tools, tool_error
from backend.database import steps

DECIDED_BY = "InsurCore Agent test"


def context_for(
    app: App,
    claim_id: str,
    evaluation: bool = False,
    store: Any = None,
    route: Route | None = None,
) -> ClaimContext:
    """What a claim agent knows of its claim, read from the app, on the direct
    route unless another is given."""
    claim = app.call("get_claim", {"claim_id": claim_id})
    on = route or Direct(app, store)
    thread = f"{claim_id}/test"
    return ClaimContext(
        claim_id=claim_id,
        customer_id=claim["customer_id"],
        evaluation=evaluation,
        route=on.for_claim(claim_id, claim["customer_id"], thread),
        decided_by=DECIDED_BY,
        recorder=StepRecorder(app, claim_id, thread),
        app=app,
        store=store,
    )


def call(name: str, call_id: str = "call-1", **args: Any) -> AIMessage:
    """A model reply that calls one tool."""
    tool_call = {"name": name, "args": args, "id": call_id, "type": "tool_call"}
    return AIMessage("", tool_calls=[tool_call])


def run_tools(context: ClaimContext, *replies: AIMessage) -> list[ToolMessage]:
    """Run the tools the replies call, as the claim graph does, and return the tool
    messages."""
    builder = claim_state_graph()
    tools = ToolNode(claim_tools(context.evaluation), handle_tool_errors=tool_error)
    builder.add_node("tools", tools)
    builder.add_edge(START, "tools")
    graph = builder.compile()
    together = AIMessage("", tool_calls=[c for r in replies for c in r.tool_calls])
    state = graph.invoke(
        {"messages": [together]}, context=context, config={"max_concurrency": 1}
    )
    return [m for m in state["messages"] if isinstance(m, ToolMessage)]


def steps_of(seeded, claim_id: str) -> list[dict]:
    """Every step recorded on a claim, in order."""
    from backend.database import attempts  # noqa: PLC0415

    query = (
        select(steps)
        .join(attempts, attempts.c.id == steps.c.attempt_id)
        .where(attempts.c.claim_id == claim_id)
        .order_by(attempts.c.number, steps.c.number)
    )
    with seeded.connect() as db:
        return [dict(row) for row in db.execute(query).mappings()]


def last_message(saver) -> BaseMessage:
    """The last message in the checkpointed state of the one claim worked, read
    from the saver itself, since a test that works a claim through the harness
    has no graph of its own to ask."""
    (thread,) = {c.config["configurable"]["thread_id"] for c in saver.list(None)}
    latest = saver.get_tuple({"configurable": {"thread_id": thread}})
    return latest.checkpoint["channel_values"]["messages"][-1]


def the_reply(saver) -> str:
    """The claim agent's reply, which must be the last message."""
    message = last_message(saver)
    assert isinstance(message, AIMessage)
    assert not message.tool_calls
    return str(message.content)
