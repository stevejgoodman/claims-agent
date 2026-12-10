"""The one way to open a Postgres connection: a 30 s timeout and one retry.

Aurora resumes from a pause in about 15 s, and the first connection attempt
that wakes it can time out or be refused. Waiting once more is enough.
"""

from typing import Any

import psycopg

CONNECT_TIMEOUT = 30


def connect(conninfo: str = "", **parameters: Any) -> psycopg.Connection:
    """Open a connection, trying a second time after an operational error.

    ``conninfo`` is a URL or keywords string, and ``parameters`` are psycopg's
    own keywords, as SQLAlchemy passes them.
    """
    parameters.setdefault("connect_timeout", CONNECT_TIMEOUT)
    try:
        return psycopg.connect(conninfo, **parameters)
    except psycopg.OperationalError:
        return psycopg.connect(conninfo, **parameters)
