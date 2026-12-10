import pytest
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import select

from agent.configuration import INSTRUCTIONS  # noqa: F401
from agent.harness import Harness, Models
from agent.persistence import Persistence
from backend.database import attempts
from tests.agent.stubs import Screener, Script, approval
from tests.agent.test_claim_graph import steps_of  # noqa: F401

EXPORTER = InMemorySpanExporter()


@pytest.fixture(scope="session", autouse=True)
def provider():
    """One tracer provider for the whole run, since OpenTelemetry takes only the
    first, exporting to memory."""
    sdk = TracerProvider()
    sdk.add_span_processor(SimpleSpanProcessor(EXPORTER))
    trace.set_tracer_provider(sdk)


@pytest.fixture
def spans():
    EXPORTER.clear()
    return EXPORTER


def names(spans) -> list[str]:
    return [s.name for s in spans.get_finished_spans()]


def test_a_claims_work_has_our_custom_spans(app, seeded, queued, store, spans):
    kept = Persistence(InMemorySaver(), store)
    steps = approval()
    from tests.agent.stubs import reply  # noqa: PLC0415

    steps.insert(1, reply(("lookup_term", {"term": "physician"})))
    steps.insert(1, reply(("search_memory", {"query": "bag"})))
    Harness(app, kept, Models(Script(steps=steps), Screener())).work(
        queued, None, evaluation=False
    )
    found = names(spans)
    for name in (
        "insureco.claim",
        "insureco.security_check",
        "insureco.lookup",
        "insureco.memory_search",
        "insureco.memory_save",
        "insureco.model_call",
    ):
        assert name in found, name
    lookup = next(s for s in spans.get_finished_spans() if s.name == "insureco.lookup")
    assert lookup.attributes["insureco.file"] == "glossary.yaml"
    assert lookup.attributes["insureco.system"]
    model = next(
        s for s in spans.get_finished_spans() if s.name == "insureco.model_call"
    )
    assert model.attributes["insureco.cost_usd"] == pytest.approx(0.002)


def test_a_held_payment_has_a_span(app, seeded, queued, store, spans):
    from sqlalchemy import insert  # noqa: PLC0415

    from backend.database import now, setting_changes  # noqa: PLC0415

    with seeded.begin() as db:
        db.execute(
            insert(setting_changes).values(
                name="approval_limit", value=1.0, changed_by=None, changed_at=now()
            )
        )
    kept = Persistence(InMemorySaver(), store)
    Harness(app, kept, Models(Script(steps=approval()), Screener())).work(
        queued, None, evaluation=False
    )
    assert "insureco.payment_held" in names(spans)


def test_the_trace_id_reaches_start_claim(app, seeded, queued, store, spans):
    kept = Persistence(InMemorySaver(), store)
    Harness(app, kept, Models(Script(steps=approval()), Screener())).work(
        queued, None, evaluation=False
    )
    root = next(s for s in spans.get_finished_spans() if s.name == "insureco.claim")
    with seeded.connect() as db:
        stored = db.execute(select(attempts.c.trace_id)).scalar_one()
    assert stored == f"{root.context.trace_id:032x}"
    check = next(
        s for s in spans.get_finished_spans() if s.name == "insureco.security_check"
    )
    assert check.context.trace_id == root.context.trace_id


def test_a_refusal_has_its_own_span(app, queued, spans, monkeypatch):
    from agent.app import AppError  # noqa: PLC0415
    from tests.agent.helpers import call, context_for, run_tools  # noqa: PLC0415

    app.start_claim(queued, "v", "t", None)
    context = context_for(app, queued)

    def refuse(operation, inputs):
        raise AppError(403, "Not yours.")

    monkeypatch.setattr(app, "call", refuse)
    run_tools(context, call("get_policy"))
    refusal = next(
        s for s in spans.get_finished_spans() if s.name == "insureco.refusal"
    )
    assert refusal.attributes["insureco.source"] == "app"
