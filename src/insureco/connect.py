"""The one way to open a Postgres connection: a 30 s timeout and one retry.

Aurora resumes from a pause in about 15 s, and the first connection attempt
that wakes it can time out or be refused. Waiting once more is enough.
"""

import psycopg

CONNECT_TIMEOUT = 30


def connect(url: str) -> psycopg.Connection:
    """Open a connection to ``url``, trying a second time after an operational error."""
    try:
        return psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT)
    except psycopg.OperationalError:
        return psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT)
