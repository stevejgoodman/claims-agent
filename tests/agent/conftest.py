"""Fixtures for the agent's tests: the app served in-process, and its direct key."""

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from langgraph.checkpoint.memory import InMemorySaver
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from agent.app import App
from memory_store import store as memory
from memory_store.settings import DIMENSIONS
from tests.backend.conftest import (  # noqa: F401
    DIRECT_KEY,
    agent_keys,
    browser,
    client,
    copy_of,
    engine,
    on_seeded,
    passwords,
    queued,
    seeded,
    set_b_claim,
    signed_in,
)


@pytest.fixture(autouse=True)
def agent_key(monkeypatch) -> None:
    """The agent's own key for the direct route, as `.env` would set it."""
    monkeypatch.setenv("CLAIMS_AGENT_API_KEY", DIRECT_KEY)


@pytest.fixture
def app(client) -> App:  # noqa: F811
    """The agent's one client to the app, over the app in-process."""
    return App(client)


@pytest.fixture
def saver() -> InMemorySaver:
    """Where a claim's graph checkpoints, in memory."""
    return InMemorySaver()


@pytest.fixture
def store(tmp_path):
    """The memory store, on a SQLite file with fake embeddings."""
    return memory.open_store(
        DeterministicFakeEmbedding(size=DIMENSIONS), sqlite_file=tmp_path / "m.db"
    )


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
