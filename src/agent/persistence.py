"""Where the agent keeps its work: checkpoints and memory, on Aurora when
AGENT_DATABASE_URL is set, otherwise in SQLite files in `.local/`."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.base import BaseStore
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from agent import settings
from insureco.connect import CONNECT_TIMEOUT
from memory_store import store as memory

SCHEMA = "agent"
CONNECTIONS = 4
CONNECTION_WAIT = 120
LOCAL = Path(__file__).resolve().parents[2] / ".local"
CHECKPOINT_FILE = LOCAL / "checkpoints.db"
MEMORY_FILE = memory.LOCAL_FILE
PREFIXES = ("checkpoint", "store")


@dataclass
class Persistence:
    """The saver the claim graphs checkpoint to, and the memory they save to."""

    saver: BaseCheckpointSaver[Any]
    store: BaseStore


@contextmanager
def pool_for(url: str) -> Generator[ConnectionPool[Any]]:
    """The worker's pool of at most CONNECTIONS connections to Aurora as
    `insureco_agent`, in its own schema."""
    settings_for_connections = {
        "autocommit": True,
        "prepare_threshold": 0,
        "row_factory": dict_row,
        "options": f"-c search_path={SCHEMA},public",
        "connect_timeout": CONNECT_TIMEOUT,
    }
    with ConnectionPool(
        url,
        min_size=0,
        max_size=CONNECTIONS,
        timeout=CONNECTION_WAIT,
        kwargs=settings_for_connections,
    ) as pool:
        yield pool


@contextmanager
def persistence(
    embed: Any = None, checkpoint_file: Path = CHECKPOINT_FILE
) -> Generator[Persistence]:
    """Open the saver and the memory store, set up, for the life of the worker."""
    url = settings.database_url()
    if url is None:
        LOCAL.mkdir(exist_ok=True)
        connection = sqlite3.connect(checkpoint_file, check_same_thread=False)
        try:
            yield Persistence(SqliteSaver(connection), memory.open_store(embed))
        finally:
            connection.close()
        return
    with pool_for(url) as pool:
        saver = PostgresSaver(pool)
        saver.setup()
        yield Persistence(saver, memory.open_store(embed, pool))


def clear() -> str:
    """Clear the agent's checkpoints and memory, and say what was cleared. The app's
    tables are never touched."""
    url = settings.database_url()
    if url is None:
        gone = [file for file in (CHECKPOINT_FILE, MEMORY_FILE) if file.exists()]
        for file in gone:
            file.unlink()
        return f"Removed {len(gone)} local files"
    with pool_for(url) as pool, pool.connection() as connection:
        found = connection.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
            (SCHEMA,),
        ).fetchall()
        tables = [
            row["table_name"] for row in found if row["table_name"].startswith(PREFIXES)
        ]
        if tables:
            names = sql.SQL(", ").join(sql.Identifier(SCHEMA, name) for name in tables)
            connection.execute(sql.SQL("TRUNCATE {}").format(names))
    return f"Cleared {len(tables)} tables in schema {SCHEMA}"
