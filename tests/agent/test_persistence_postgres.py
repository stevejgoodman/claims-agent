"""The agent's persistence on a real Postgres with pgvector, skipped unless one is
given: see tests/insureco/test_db_init_postgres.py for TEST_POSTGRES_URL. The test
makes its own database and removes it afterwards."""

import os
import threading
import uuid

import psycopg
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from psycopg import sql
from psycopg.conninfo import make_conninfo

from agent import persistence
from memory_store.settings import DIMENSIONS

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")


@pytest.fixture
def empty_schema(monkeypatch):
    name = f"persist_{uuid.uuid4().hex[:8]}"
    assert URL
    with psycopg.connect(URL, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(URL, dbname=name)
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier("agent")))
    monkeypatch.setenv("AGENT_DATABASE_URL", url)
    yield
    with psycopg.connect(URL, autocommit=True) as connection:
        connection.execute(
            sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
        )


@pytest.mark.usefixtures("empty_schema")
def test_two_persistences_opened_at_once_both_set_up():
    together = threading.Barrier(2)
    failures: list[BaseException] = []

    def open_one() -> None:
        together.wait()
        try:
            with persistence.persistence(DeterministicFakeEmbedding(size=DIMENSIONS)):
                pass
        except BaseException as error:  # noqa: BLE001 (reported below)
            failures.append(error)

    threads = [threading.Thread(target=open_one) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not any(thread.is_alive() for thread in threads), "setup deadlocked"
    assert failures == []
