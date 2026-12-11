"""The memory store: a `PostgresStore` over a pool when the worker has one, else a
`SqliteStore` with `sqlite-vec` in `.local/`."""

import sqlite3
from pathlib import Path
from typing import Any

from langchain_core.embeddings import Embeddings
from langgraph.store.base import BaseStore
from langgraph.store.postgres import PostgresStore
from psycopg_pool import ConnectionPool

from memory_store.settings import (
    DIMENSIONS,
    EMBEDDING_MODEL,
    RESULTS,
    TEXT_FIELD,
    Memory,
    Recalled,
    index_config,
    namespace,
)

KEPT = {"claim_id", "decision", "payout"}
LOCAL_FILE = Path(__file__).resolve().parents[2] / ".local" / "memory.db"


def openai_embeddings() -> Embeddings:
    """The embedding model memory is indexed with, read from OPENAI_API_KEY."""
    from langchain_openai import OpenAIEmbeddings  # noqa: PLC0415

    return OpenAIEmbeddings(model=EMBEDDING_MODEL, dimensions=DIMENSIONS)


def open_store(
    embed: Embeddings | None = None,
    pool: ConnectionPool[Any] | None = None,
    sqlite_file: Path = LOCAL_FILE,
) -> BaseStore:
    """Open the store on the pool when there is one, or on a SQLite file, and set it
    up. A pool means AGENT_DATABASE_URL was set."""
    config = index_config(embed or openai_embeddings())
    if pool is not None:
        store = PostgresStore(pool, index=config)  # ty: ignore[invalid-argument-type]
    else:
        from langgraph.store.sqlite import SqliteStore  # noqa: PLC0415 (not on Lambda)

        sqlite_file.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            sqlite_file, check_same_thread=False, isolation_level=None
        )
        store = SqliteStore(connection, index=config)  # ty: ignore[invalid-argument-type]
    store.setup()
    return store


def save(store: BaseStore, memory: Memory) -> str:
    """Save a decided claim to its customer's memory, once: saving it again
    replaces its note. Returns the line recorded as the memory_save step."""
    note = {TEXT_FIELD: memory.text(), **memory.model_dump(include=KEPT)}
    store.put(namespace(memory.customer_id), memory.claim_id, note)
    return f"Saved {memory.claim_id} to {memory.customer_id}'s memory"


def search(
    store: BaseStore, customer_id: str, claim_id: str, query: str
) -> list[Recalled]:
    """Search one customer's memory for what bears on a claim of theirs, leaving
    out that claim's own save."""
    # No TTL refresh: that's an UPDATE, and insureco_memory may only read.
    found = store.search(
        namespace(customer_id), query=query, limit=RESULTS + 1, refresh_ttl=False
    )
    return [Recalled(**item.value) for item in found if item.key != claim_id][:RESULTS]
