"""Our own spans and attributes, on whatever tracer provider is registered: ADOT's
when the worker runs under `opentelemetry-instrument`, where OpenInference traces
LangChain and LangGraph on the same provider. Without a provider they do nothing."""

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from langchain_core.messages import BaseMessage
from opentelemetry import trace
from opentelemetry.trace import Span

from agent.models import usage_of

TRACER = "insureco.agent"
INVALID_TRACE = 0


def tracer() -> trace.Tracer:
    """The tracer for our spans."""
    return trace.get_tracer(TRACER)


@contextmanager
def claim_span(claim_id: str) -> Generator[str]:
    """The root span of one attempt's work on a claim, yielding its trace id for
    `start_claim`. Without a provider the id is a fresh one."""
    with tracer().start_as_current_span(
        "insureco.claim", attributes={"insureco.claim_id": claim_id}
    ) as span:
        number = span.get_span_context().trace_id
        yield f"{number:032x}" if number != INVALID_TRACE else uuid.uuid4().hex


@contextmanager
def step_span(name: str, **attributes: Any) -> Generator[Span]:
    """A span for one thing the claim agent did, with its attributes."""
    with tracer().start_as_current_span(f"insureco.{name}") as span:
        for key, value in attributes.items():
            span.set_attribute(f"insureco.{key}", value)
        yield span


class ModelCall:
    """A span around one model call, which takes its cost from the reply."""

    def __init__(self, span: Span) -> None:
        self.span = span

    def cost(self, reply: BaseMessage) -> None:
        """Put the call's tokens and OpenRouter's cost on the span."""
        input_tokens, output_tokens, cost = usage_of(reply)
        self.span.set_attribute("insureco.input_tokens", input_tokens)
        self.span.set_attribute("insureco.output_tokens", output_tokens)
        self.span.set_attribute("insureco.cost_usd", cost)


@contextmanager
def model_call() -> Generator[ModelCall]:
    """Wrap one model call in a span."""
    with tracer().start_as_current_span("insureco.model_call") as span:
        yield ModelCall(span)


def flush_traces() -> None:
    """Send the spans still waiting, as the worker exits."""
    flush = getattr(trace.get_tracer_provider(), "force_flush", None)
    if flush is not None:
        flush()
