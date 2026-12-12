"""Memory as the Gateway's Lambda target, called as the Gateway calls it, over a
SQLite store with fake embeddings in place of Aurora and OpenAI."""

import logging
import os
from contextlib import contextmanager

import psycopg
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding

from insureco.connect import with_ca_bundle
from insureco.lambda_target import ToolRefused
from insureco.secret_store import EmptySecret
from memory_store import lambda_handler
from memory_store import store as memory
from memory_store.lambda_handler import MemoryTarget, handler, load_secrets, store_on
from memory_store.settings import DIMENSIONS, OPENAI_KEY
from tests.gateway_context import gateway_context
from tests.import_blocking import imports_without
from tests.memory_store.test_store import note

SEARCH = gateway_context("memory___search_memory")
MEMORY_URL = (
    "postgresql://insureco_memory:pw@db.example.com:5432/insureco"
    "?sslmode=verify-full&sslrootcert=/elsewhere/global-bundle.pem"
)


class CountingSecrets:
    def __init__(self, values: dict[str, str | None]) -> None:
        self.values = values
        self.reads: list[str] = []

    def read(self, name: str) -> str | None:
        self.reads.append(name)
        return self.values[name]

    def write(self, name: str, value: str) -> None:
        raise AssertionError(f"{name} written")


SECRETS: dict[str, str | None] = {
    "insureco-dev/openai-key": "sk-test",
    "insureco-dev/database/insureco_memory": MEMORY_URL,
}


@pytest.fixture
def on_lambda(tmp_path, monkeypatch):
    """A fresh copy of the function: its secrets in a fake Secrets Manager, and
    a SQLite store holding two customers' claims where Aurora would be. Yields
    the secrets read and the URLs the store was opened on."""
    store = memory.open_store(
        DeterministicFakeEmbedding(size=DIMENSIONS), sqlite_file=tmp_path / "m.db"
    )
    memory.save(store, note("CLM-1", "CUS-1"))
    memory.save(store, note("CLM-2", "CUS-2"))
    secrets = CountingSecrets(SECRETS)
    opened: list[str] = []

    @contextmanager
    def sqlite_store_on(url, embed):
        opened.append(url)
        yield store

    monkeypatch.setenv("INSURECO_ENV", "dev")
    monkeypatch.delenv(OPENAI_KEY, raising=False)
    monkeypatch.setattr(lambda_handler, "SecretsManager", lambda: secrets)
    monkeypatch.setattr(lambda_handler, "store_on", sqlite_store_on)
    lambda_handler.database_url.cache_clear()
    yield secrets, opened
    lambda_handler.database_url.cache_clear()


def claims_found(answer) -> list[str]:
    return [each["claim_id"] for each in answer]


def test_a_search_finds_the_customers_earlier_claim(on_lambda):
    found = handler(
        {"customer_id": "CUS-1", "claim_id": "CLM-9", "query": "laptop"}, SEARCH
    )

    assert claims_found(found) == ["CLM-1"]
    assert found[0]["decision"] == "approve"


def test_a_search_never_finds_another_customers_claim(on_lambda):
    found = handler(
        {"customer_id": "CUS-2", "claim_id": "CLM-9", "query": "laptop"}, SEARCH
    )

    assert claims_found(found) == ["CLM-2"]


def test_a_search_leaves_out_the_claims_own_save(on_lambda):
    found = handler(
        {"customer_id": "CUS-1", "claim_id": "CLM-1", "query": "laptop"}, SEARCH
    )

    assert found == []


def test_inputs_that_dont_fit_are_refused(on_lambda):
    with pytest.raises(ToolRefused, match="query: String should have at least 1"):
        handler({"customer_id": "CUS-1", "claim_id": "CLM-9", "query": "  "}, SEARCH)


def test_another_tool_is_refused(on_lambda):
    with pytest.raises(ToolRefused, match="no tool memory___save_memory"):
        handler({}, gateway_context("memory___save_memory"))


def test_the_secrets_are_read_once_over_two_invocations(on_lambda):
    secrets, opened = on_lambda
    inputs = {"customer_id": "CUS-1", "claim_id": "CLM-9", "query": "laptop"}

    handler(dict(inputs), SEARCH)
    handler(dict(inputs), SEARCH)

    assert sorted(secrets.reads) == sorted(SECRETS)
    assert os.environ[OPENAI_KEY] == "sk-test"
    assert opened == [with_ca_bundle(MEMORY_URL)] * 2
    assert "/elsewhere/" not in opened[0]


class MissingTables:
    def search(self, *args, **kwargs):
        raise psycopg.errors.UndefinedTable("relation store does not exist")


def test_a_store_not_set_up_finds_nothing_and_says_so(on_lambda, monkeypatch, caplog):
    @contextmanager
    def store_without_tables(url, embed):
        yield MissingTables()

    monkeypatch.setattr(lambda_handler, "store_on", store_without_tables)

    with caplog.at_level(logging.WARNING):
        found = handler(
            {"customer_id": "CUS-1", "claim_id": "CLM-9", "query": "laptop"}, SEARCH
        )

    assert found == []
    assert "aren't there yet" in caplog.text


def test_an_empty_secret_is_refused_by_name():
    secrets = CountingSecrets({**SECRETS, "insureco-dev/openai-key": None})

    with pytest.raises(EmptySecret, match="insureco-dev/openai-key"):
        load_secrets(secrets, "dev")


def test_the_handler_needs_only_the_memory_zips_packages():
    blocked = (
        "agent",
        "backend",
        "context_layer",
        "evals",
        "yaml",
        "sqlite_vec",
        "langgraph.store.sqlite",
        "langgraph.checkpoint.sqlite",
    )

    assert imports_without("memory_store.lambda_handler", blocked) == ""


@pytest.mark.aurora
def test_a_search_of_the_deployed_store_answers():
    """Run with `MEMORY_DATABASE_URL` as `insureco_memory`: `pytest -m aurora`."""
    url = os.environ.get("MEMORY_DATABASE_URL")
    if not url:
        pytest.skip("MEMORY_DATABASE_URL isn't set")
    target = MemoryTarget(
        lambda: store_on(
            with_ca_bundle(url), DeterministicFakeEmbedding(size=DIMENSIONS)
        )
    )

    found = target.search_memory("CUS-3001", "CLM-0000", "laptop")

    assert isinstance(found, list)
