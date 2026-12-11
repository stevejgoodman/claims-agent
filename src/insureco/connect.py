"""The one way to open a Postgres connection: a 30 s timeout and one retry.

Aurora resumes from a pause in about 15 s, and the first connection attempt
that wakes it can time out or be refused. Waiting once more is enough.
"""

from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import psycopg

CONNECT_TIMEOUT = 30
CA_BUNDLE = (
    Path(__file__).resolve().parents[2] / "infra" / "certs" / "global-bundle.pem"
)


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


def with_ca_bundle(url: str) -> str:
    """The URL with `sslrootcert` naming the CA bundle beside this code."""
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["sslrootcert"] = str(CA_BUNDLE)
    return parts._replace(query=urlencode(query, safe="/", quote_via=quote)).geturl()
