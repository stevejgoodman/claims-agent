"""The claim agent's and the security check's models, on OpenRouter, and what a model
call cost."""

from typing import Any

from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI

from agent import settings

OPENROUTER_URL = "https://openrouter.ai/api/v1"
TIMEOUT = 120
RETRIES = 5


def chat_model(name: str, reasoning_effort: str) -> ChatOpenAI:
    """A model on OpenRouter, which reports each call's cost in its usage."""
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_URL,
        api_key=settings.openrouter_key(),
        reasoning_effort=reasoning_effort,
        timeout=TIMEOUT,
        max_retries=RETRIES,
    )


def usage_of(reply: BaseMessage) -> tuple[int, int, float]:
    """A reply's input tokens, output tokens and cost in US dollars, as OpenRouter
    reports them."""
    metadata: dict[str, Any] = getattr(reply, "usage_metadata", None) or {}
    token_usage = reply.response_metadata.get("token_usage") or {}
    return (
        int(metadata.get("input_tokens", 0)),
        int(metadata.get("output_tokens", 0)),
        float(token_usage.get("cost") or 0.0),
    )
