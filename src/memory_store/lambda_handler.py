"""Memory as the Gateway's `memory` target: a search of one customer's memories on
Aurora, as `insureco_memory`, which may only read the store's tables.

A copy reads its database URL and the OpenAI key from their secrets once, then
opens one connection for each invocation. It never sets the store up: the worker
does. Until it has, a search finds nothing and says so in the log."""

import logging
import os
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from functools import cache
from typing import Any

import psycopg
from langchain_core.embeddings import Embeddings
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from psycopg.rows import dict_row

from insureco.connect import connect, with_ca_bundle
from insureco.lambda_target import Query, Tools, call_tool
from insureco.names import ENV_VARIABLE, MEMORY, database_secret, openai_key_secret
from insureco.secret_store import Secrets, SecretsManager, required
from memory_store import store as memory
from memory_store.settings import OPENAI_KEY, Recalled, index_config

log = logging.getLogger(__name__)

NOT_SET_UP = "The memory store's tables aren't there yet, so nothing was found"

OpenStore = Callable[[], AbstractContextManager[BaseStore]]


def load_secrets(secrets: Secrets, env_name: str) -> str:
    """Put the OpenAI key where the embeddings read it, and return the database
    URL with this copy's CA bundle."""
    os.environ[OPENAI_KEY] = required(secrets, openai_key_secret(env_name))
    return with_ca_bundle(required(secrets, database_secret(env_name, MEMORY)))


@cache
def database_url() -> str:
    """The `insureco_memory` URL, read with the OpenAI key on a copy's first call."""
    return load_secrets(SecretsManager(), os.environ[ENV_VARIABLE])


@contextmanager
def store_on(url: str, embed: Embeddings) -> Generator[BaseStore]:
    """The store over one connection to Postgres, closed after the search."""
    with connect(
        url, autocommit=True, prepare_threshold=0, row_factory=dict_row
    ) as connection:
        yield PostgresStore(connection, index=index_config(embed))  # ty: ignore[invalid-argument-type]


def aurora_store() -> AbstractContextManager[BaseStore]:
    """The store on Aurora as `insureco_memory`, with OpenAI's embeddings."""
    return store_on(database_url(), memory.openai_embeddings())


class MemoryTarget:
    """The memory target's one tool, over a store opened for each call."""

    def __init__(self, open_store: OpenStore = aurora_store) -> None:
        self.open_store = open_store

    def search_memory(
        self, customer_id: str, claim_id: str, query: Query
    ) -> list[Recalled]:
        """Search what we remember about the customer from their earlier claims."""
        with self.open_store() as store:
            try:
                return memory.search(store, customer_id, claim_id, query)
            except psycopg.errors.UndefinedTable:
                log.warning(NOT_SET_UP)
                return []

    def tools(self) -> Tools:
        """The target's tools by name."""
        return {self.search_memory.__name__: self.search_memory}


def handler(event: dict[str, Any], context: Any) -> Any:
    """Lambda's entry point: search memory as the Gateway asked."""
    return call_tool(MemoryTarget().tools(), event, context)
