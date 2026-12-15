"""A claim's trace as an evaluator reads it: LangChain and LangGraph traced by
OpenInference, beside our own spans, on the tests' one tracer provider."""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from openinference.instrumentation.langchain import LangChainInstrumentor

from agent.claim_graph import CLAIM_AGENT
from agent.harness import Harness, Models
from agent.persistence import Persistence
from tests.agent.helpers import the_reply
from tests.agent.stubs import Screener, Script, approval

OPENINFERENCE = "openinference.instrumentation.langchain"


@pytest.fixture
def traced(spans):
    """OpenInference instruments LangChain for one test, as the worker's
    `opentelemetry-instrument` does."""
    instrumentor = LangChainInstrumentor()
    instrumentor.instrument()
    yield spans
    instrumentor.uninstrument()


@pytest.fixture
def saver():
    return InMemorySaver()


@pytest.fixture
def worked(app, queued, store, saver, traced):
    """The finished spans of an approved claim, worked under OpenInference."""
    kept = Persistence(saver, store)
    Harness(app, kept, Models(Script(steps=approval()), Screener())).work(
        queued, None, evaluation=False
    )
    return traced.get_finished_spans()


def test_langchain_is_traced_by_openinference(worked):
    scopes = {s.instrumentation_scope.name for s in worked}
    assert OPENINFERENCE in scopes


def test_our_spans_share_the_claims_trace(worked):
    root = next(s for s in worked if s.name == "insureco.claim")
    check = next(s for s in worked if s.name == "insureco.security_check")
    graph = [s for s in worked if s.instrumentation_scope.name == OPENINFERENCE]
    assert check.context.trace_id == root.context.trace_id
    assert {s.context.trace_id for s in graph} == {root.context.trace_id}


def test_the_claim_agents_span_holds_the_claim_and_the_reply(worked, saver, queued):
    (agent,) = [s for s in worked if s.name == CLAIM_AGENT]
    assert agent.attributes["openinference.span.kind"] == "AGENT"
    (first,) = json.loads(agent.attributes["input.value"])["messages"]
    assert first["data"]["content"] == f"Claim {queued}"
    last = json.loads(agent.attributes["output.value"])["messages"][-1]
    assert last["type"] == "ai"
    assert not last["data"]["tool_calls"]
    assert last["data"]["content"] == the_reply(saver)
