"""The database connection each request works in."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import Connection

from backend.database import engine, transaction


def database() -> Iterator[Connection]:
    """Open the database for one request, in a transaction committed at its end."""
    with transaction(engine()) as connection:
        yield connection


# Committed before the response is sent
Database = Annotated[Connection, Depends(database, scope="function")]
