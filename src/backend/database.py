"""The app's tables, the engine that reaches them, and inserting rows only if absent.

With DATABASE_URL set the app uses Postgres, where the tables sit in schema `app`;
otherwise a SQLite file in `.local/`. On Lambda each copy of the app opens a
connection per request and keeps none.
"""

import os
import threading
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Connection,
    Date,
    DateTime,
    Dialect,
    Engine,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    TypeDecorator,
    UniqueConstraint,
    create_engine,
    event,
    make_url,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.pool import ConnectionPoolEntry, NullPool

from backend.enums import (
    FEWEST_CLAIM_AGENTS,
    MOST_CLAIM_AGENTS,
    AttemptState,
    DecisionKind,
    LabeledSet,
    PaymentState,
    Route,
    RunKind,
    RunStatus,
    StepKind,
)
from backend.environment import deployed
from insureco.connect import connect

ROOT = Path(__file__).resolve().parents[2]
SQLITE_FILE = ROOT / ".local" / "app.db"
SCHEMA = "app"
DATABASE_URL = "DATABASE_URL"
POOL_SIZE = 4
POOL_WAIT_SECONDS = 120
ACTIVE_RUN = (RunStatus.REQUESTED, RunStatus.RUNNING)

metadata = MetaData()


def money() -> Numeric:
    """A column type for US dollars to the cent, read back as a float."""
    return Numeric(12, 2, asdecimal=False)


class When(TypeDecorator):
    """A moment in time, always read back in UTC, though SQLite keeps no zone."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: datetime | None, dialect: Dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value


def when() -> When:
    """A column type for a moment in time, in UTC."""
    return When()


def one_of(values: type[StrEnum]) -> Enum:
    """A column type holding one of an enumeration's values, checked by the database."""
    return Enum(
        values,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda kinds: [kind.value for kind in kinds],
    )


handlers = Table(
    "handlers",
    metadata,
    Column("handler_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("email", String, nullable=False, unique=True),
    Column("role", String, nullable=False),
    Column("can_sign_off_over_limit", Boolean, nullable=False),
    Column("password_hash", String, nullable=True),
)

customers = Table(
    "customers",
    metadata,
    Column("customer_id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("email", String, nullable=False),
    Column("phone", String, nullable=False),
    Column("date_of_birth", Date, nullable=False),
    Column("customer_since", Date, nullable=False),
    Column("address", JSON, nullable=False),
)

earlier_claims = Table(
    "earlier_claims",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("claim_id", String, nullable=False),
    Column("filed_on", Date, nullable=False),
    Column("incident_date", Date, nullable=False),
    Column("claim_type", String, nullable=False),
    Column("summary", Text, nullable=False),
    Column("outcome", String, nullable=False),
    Column("amount_paid", money(), nullable=False),
    UniqueConstraint("customer_id", "claim_id"),
)

policies = Table(
    "policies",
    metadata,
    Column("policy_id", String, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("plan", String, nullable=False),
    Column("purchased_on", Date, nullable=False),
    Column("sold_through", String, nullable=False),
    Column("status", String, nullable=False),
    Column("add_ons", JSON, nullable=False),
    Column("trip", JSON, nullable=False),
    Column("travelers", JSON, nullable=False),
)

claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("policy_id", ForeignKey("policies.policy_id"), nullable=False),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("claim_type", String, nullable=False),
    Column("submitted_on", Date, nullable=False),
    Column("incident_date", Date, nullable=False),
    Column("incident_location", String, nullable=False),
    Column("summary", Text, nullable=False),
    Column("story", Text, nullable=False),
    Column("items", JSON, nullable=False),
    Column("documents", JSON, nullable=False),
    Column("amount_claimed", money(), nullable=False),
    Column("source_claim_id", ForeignKey("claims.claim_id"), nullable=True),
    Column("run_id", ForeignKey("runs.run_id"), nullable=True),
)

labeled_set_claims = Table(
    "labeled_set_claims",
    metadata,
    Column("labeled_set", one_of(LabeledSet), primary_key=True),
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("tiny", Boolean, nullable=False),
)

expected_decisions = Table(
    "expected_decisions",
    metadata,
    Column("labeled_set", one_of(LabeledSet), primary_key=True),
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("decision", one_of(DecisionKind), nullable=False),
    Column("payout", money(), nullable=False),
    Column("calculation", JSON, nullable=False),
    Column("reason", Text, nullable=False),
    Column("tags", JSON, nullable=False),
)

attempts = Table(
    "attempts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("run_id", ForeignKey("runs.run_id"), nullable=True),
    Column("number", Integer, nullable=False),
    Column("state", one_of(AttemptState), nullable=False),
    Column("error", Text, nullable=True),
    Column("agent_version", String, nullable=False),
    Column("trace_id", String, nullable=False),
    Column("started_at", when(), nullable=False),
    Column("ended_at", when(), nullable=True),
    Column("input_tokens", Integer, nullable=False, default=0),
    Column("output_tokens", Integer, nullable=False, default=0),
    Column("cost", Numeric(12, 6, asdecimal=False), nullable=False, default=0),
    Column("security_check", Text, nullable=True),
    UniqueConstraint("claim_id", "number"),
)

Index(
    "one_unclosed_attempt_per_claim",
    attempts.c.claim_id,
    unique=True,
    sqlite_where=attempts.c.state == AttemptState.UNCLOSED,
    postgresql_where=attempts.c.state == AttemptState.UNCLOSED,
)

calculations = Table(
    "calculations",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("attempt_id", ForeignKey("attempts.id"), nullable=False),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    Column("lines", JSON, nullable=False),
    Column("total", money(), nullable=False),
    Column("needs_sign_off", Boolean, nullable=False),
    Column("calculated_at", when(), nullable=False),
)

decisions = Table(
    "decisions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False, unique=True),
    Column("attempt_id", ForeignKey("attempts.id"), nullable=False),
    Column("decision", one_of(DecisionKind), nullable=False),
    Column("payout", money(), nullable=False),
    Column("calculation_id", ForeignKey("calculations.id"), nullable=True),
    Column("section", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_by", String, nullable=False),
    Column("decided_at", when(), nullable=False),
    Column("manual_version", String, nullable=False),
)

payments = Table(
    "payments",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False, unique=True),
    Column("amount", money(), nullable=False),
    Column("state", one_of(PaymentState), nullable=False),
    Column("signed_off_by", ForeignKey("handlers.handler_id"), nullable=True),
    Column("signed_off_at", when(), nullable=True),
    Column("paid_at", when(), nullable=True),
)

setting_changes = Table(
    "setting_changes",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("name", String, nullable=False),
    Column("value", JSON, nullable=False),
    Column("changed_by", ForeignKey("handlers.handler_id"), nullable=True),
    Column("changed_at", when(), nullable=False),
)

steps = Table(
    "steps",
    metadata,
    Column("step_id", String, primary_key=True),
    Column("attempt_id", ForeignKey("attempts.id"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("recorded_at", when(), nullable=False),
    Column("kind", one_of(StepKind), nullable=False),
    Column("line", Text, nullable=False),
    Column("sources", JSON, nullable=False),
    Column("result", Text, nullable=True),
    Column("error", Text, nullable=True),
    UniqueConstraint("attempt_id", "number"),
)

runs = Table(
    "runs",
    metadata,
    Column("run_id", Integer, primary_key=True, autoincrement=True),
    Column("kind", one_of(RunKind), nullable=False),
    Column("status", one_of(RunStatus), nullable=False),
    Column("started_by", ForeignKey("handlers.handler_id"), nullable=False),
    Column("claim_agents", Integer, nullable=False),
    Column("route", one_of(Route), nullable=True),
    Column("requested_at", when(), nullable=False),
    Column("started_at", when(), nullable=True),
    Column("ended_at", when(), nullable=True),
    Column("heartbeat_at", when(), nullable=False),
    Column("labeled_set", one_of(LabeledSet), nullable=True),
    Column("tiny", Boolean, nullable=True),
    Column("summary", JSON, nullable=True),
    Column("measures", JSON, nullable=True),
    CheckConstraint(
        f"claim_agents BETWEEN {FEWEST_CLAIM_AGENTS} AND {MOST_CLAIM_AGENTS}",
        name="claim_agents_in_range",
    ),
)

# Only one run is requested or running at a time, even when two start at once
Index(
    "one_active_run",
    runs.c.status.in_(ACTIVE_RUN),
    unique=True,
    sqlite_where=runs.c.status.in_(ACTIVE_RUN),
    postgresql_where=runs.c.status.in_(ACTIVE_RUN),
)

run_claims = Table(
    "run_claims",
    metadata,
    Column("run_id", ForeignKey("runs.run_id"), primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False),
    UniqueConstraint("run_id", "claim_id"),
)

# A single row: when the agent worker last polled, and on which route
worker = Table(
    "worker",
    metadata,
    Column("worker_id", Integer, primary_key=True, autoincrement=False),
    Column("last_seen_at", when(), nullable=False),
    Column("route", one_of(Route), nullable=False),
)

sessions = Table(
    "sessions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("handler_id", ForeignKey("handlers.handler_id"), nullable=False),
    Column("created_at", when(), nullable=False),
    Column("expires_at", when(), nullable=False),
)

sign_in_failures = Table(
    "sign_in_failures",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("email", String, nullable=False, index=True),
    Column("failed_at", when(), nullable=False),
)


SQLITE_WAIT_SECONDS = 60
# SQLite lets one writer in, and deadlocks two requests that read before they write,
# so a local app takes its requests' transactions one at a time.
ONE_AT_A_TIME = threading.Lock()


@contextmanager
def transaction(db_engine: Engine) -> Generator[Connection]:
    """Open a transaction for one request, committed at its end. On SQLite it waits
    for the requests before it, and must not be nested within a request."""
    if db_engine.dialect.name != "sqlite":
        with db_engine.begin() as connection:
            yield connection
        return
    if not ONE_AT_A_TIME.acquire(timeout=SQLITE_WAIT_SECONDS):
        raise TimeoutError("The local database stayed busy with other requests.")
    try:
        with db_engine.begin() as connection:
            yield connection
    finally:
        ONE_AT_A_TIME.release()


def now() -> datetime:
    """The current moment, in UTC."""
    return datetime.now(UTC)


def _on_sqlite_connect(connection: DBAPIConnection, _: ConnectionPoolEntry) -> None:
    """Turn on foreign key checks, and leave transactions to SQLAlchemy.

    pysqlite's own transaction handling breaks SAVEPOINT, so it is switched off and
    each transaction begins explicitly (SQLAlchemy's documented recipe).
    """
    connection.cursor().execute("PRAGMA foreign_keys = ON")
    connection.cursor().execute("PRAGMA journal_mode = WAL")
    connection.isolation_level = None


def _begin_on_sqlite(connection: Connection) -> None:
    """Begin each SQLite transaction explicitly."""
    connection.exec_driver_sql("BEGIN")


def engine_for(url: str | None) -> Engine:
    """Make the engine for a database URL, or for the local SQLite file without one."""
    if not url:
        SQLITE_FILE.parent.mkdir(exist_ok=True)
        url = f"sqlite:///{SQLITE_FILE}"
    address = make_url(url)
    if address.get_backend_name() == "sqlite":
        sqlite_engine = create_engine(
            address, connect_args={"timeout": SQLITE_WAIT_SECONDS}
        )
        event.listen(sqlite_engine, "connect", _on_sqlite_connect)
        event.listen(sqlite_engine, "begin", _begin_on_sqlite)
        return sqlite_engine
    pooling: dict[str, Any] = (
        {"poolclass": NullPool}
        if deployed()
        else {
            "pool_size": POOL_SIZE,
            "max_overflow": 0,
            "pool_timeout": POOL_WAIT_SECONDS,
        }
    )
    postgres_engine = create_engine(
        address.set(drivername="postgresql+psycopg"),
        execution_options={"schema_translate_map": {None: SCHEMA}},
        **pooling,
    )
    event.listen(postgres_engine, "do_connect", _connect_to_postgres)
    return postgres_engine


def _connect_to_postgres(
    dialect: Dialect,
    connection_record: ConnectionPoolEntry,
    cargs: tuple[Any, ...],
    cparams: dict[str, Any],
) -> DBAPIConnection:
    """Open Postgres connections with a timeout and one retry, for Aurora's resume."""
    return connect(*cargs, **cparams)  # ty: ignore[invalid-explicit-return]


def database_url() -> str | None:
    """The app's database URL, from DATABASE_URL; none means the local SQLite file."""
    return os.getenv(DATABASE_URL)


@cache
def engine() -> Engine:
    """The app's engine, made once per process."""
    return engine_for(database_url())


def database_name(url: str | None) -> str:
    """Name a database by its URL: `local` for the SQLite file."""
    if not url:
        return "local"
    return make_url(url).database or ""


def dialect_insert(db: Connection, table: Table):
    """An INSERT on the connection's dialect, which can say what to do on a conflict."""
    dialect = postgresql if db.dialect.name == "postgresql" else sqlite
    return dialect.insert(table)


def upsert(db: Connection, table: Table, row: dict) -> None:
    """Insert a row, or update the one with its primary key."""
    columns = [column.name for column in table.primary_key]
    statement = dialect_insert(db, table).values(row)
    updates = {name: value for name, value in row.items() if name not in columns}
    db.execute(statement.on_conflict_do_update(index_elements=columns, set_=updates))


def insert_if_absent(
    db: Connection, table: Table, rows: Sequence[dict], key: Sequence[str] = ()
) -> int:
    """Insert the rows whose natural key isn't there yet; return how many went in.

    The key is the table's primary key unless named.
    """
    if not rows:
        return 0
    columns = list(key) or [column.name for column in table.primary_key]
    statement = (
        dialect_insert(db, table)
        .on_conflict_do_nothing(index_elements=columns)
        .returning(*(table.c[name] for name in columns))
    )
    # psycopg can't count a many-row insert's rows, so count the rows it returns.
    return len(db.execute(statement, list(rows)).all())
