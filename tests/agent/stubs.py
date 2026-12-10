"""Stand-in models for the claim agent and the security check."""

import json
from collections.abc import Callable
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda

from agent.security_check import SecurityCheck

Step = AIMessage | Callable[[list[BaseMessage]], AIMessage] | Exception
USAGE = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
COST = {"token_usage": {"cost": 0.002}}


class Script(BaseChatModel):
    """A model that answers with its steps in order: a message, a function of the
    conversation so far, or an error to raise."""

    steps: list[Any]
    used: int = 0

    @property
    def _llm_type(self) -> str:
        return "script"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if self.used >= len(self.steps):
            raise AssertionError("The model was called more often than scripted")
        step = self.steps[self.used]
        self.used += 1
        if isinstance(step, Exception):
            raise step
        reply = step(messages) if callable(step) else step
        return ChatResult(generations=[ChatGeneration(message=reply)])


class Screener(BaseChatModel):
    """A security check that finds an instruction or not."""

    found: bool = False
    reason: str = "Nothing in the claim instructs a handler."
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "screener"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        raise AssertionError("The check only answers structured output")

    def with_structured_output(self, schema, **kwargs):
        def answer(_):
            self.calls += 1
            raw = AIMessage("", usage_metadata=USAGE, response_metadata=COST)
            parsed = SecurityCheck(instructions_found=self.found, reason=self.reason)
            return {"raw": raw, "parsed": parsed}

        return RunnableLambda(answer)


def reply(*calls: tuple[str, dict[str, Any]], text: str = "") -> AIMessage:
    """A model reply that calls tools, with its tokens and cost."""
    tool_calls = [
        {"name": name, "args": args, "id": f"{name}-{n}", "type": "tool_call"}
        for n, (name, args) in enumerate(calls)
    ]
    return AIMessage(
        text, tool_calls=tool_calls, usage_metadata=USAGE, response_metadata=COST
    )


def last_total(messages: list[BaseMessage]) -> float:
    """The total of the Calculation the last tool message holds."""
    tool = next(m for m in reversed(messages) if isinstance(m, ToolMessage))
    return json.loads(str(tool.content))["total"]


def approve_with(total_from: str = "calculate_payout") -> Step:
    """A reply that approves for exactly what the payout tool worked out."""

    def approve(messages: list[BaseMessage]) -> AIMessage:
        return reply(
            (
                "record_decision",
                {
                    "decision": "approve",
                    "payout": last_total(messages),
                    "section": "Policy wording 3",
                    "reason": "Covered delay with receipts.",
                },
            )
        )

    return approve


HOTEL = {
    "description": "Airport hotel",
    "amount": 90.0,
    "quantity": 1,
    "kind": "expense",
    "nights": 0,
    "hours": 0,
}


def approval() -> list[Step]:
    """A claim agent that reads the claim, works out a payout and approves it."""
    return [
        reply(("get_claim", {})),
        reply(
            (
                "calculate_payout",
                {"benefit": "trip_delay", "lines": [HOTEL], "paid_by_others": 0},
            )
        ),
        approve_with(),
    ]


def decline() -> list[Step]:
    """A claim agent that declines."""
    return [
        reply(("get_claim", {})),
        reply(
            (
                "record_decision",
                {
                    "decision": "decline",
                    "payout": 0,
                    "section": "Policy wording 9",
                    "reason": "An exclusion applies.",
                },
            )
        ),
    ]


class Responder(BaseChatModel):
    """A model that answers each conversation from the conversation alone, so claim
    agents working side by side don't share a script. `respond` gets the claim's id
    and the number of tool results so far."""

    respond: Any
    pause: float = 0.0

    @property
    def _llm_type(self) -> str:
        return "responder"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        import time  # noqa: PLC0415

        time.sleep(self.pause)
        claim_id = str(messages[1].content).removeprefix("Claim ")
        done = sum(isinstance(m, ToolMessage) for m in messages)
        reply = self.respond(claim_id, done)
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply)])


def declines(claim_id: str, done: int) -> AIMessage:
    """Read the claim, then decline it."""
    if done == 0:
        return reply(("get_claim", {}))
    return decline()[1]  # ty: ignore[invalid-explicit-return]
