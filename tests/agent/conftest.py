"""Fixtures for the agent's tests: the app served in-process, and its direct key."""

import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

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
def store(tmp_path):
    """The memory store, on a SQLite file with fake embeddings."""
    return memory.open_store(
        DeterministicFakeEmbedding(size=DIMENSIONS), sqlite_file=tmp_path / "m.db"
    )
