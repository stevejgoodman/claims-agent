"""The app's tables, on SQLite and as Postgres would create them."""

from datetime import UTC

import pytest
from sqlalchemy import event, insert, inspect, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool, QueuePool
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.database import (
    SCHEMA,
    _connect_to_postgres,
    attempts,
    database_name,
    engine_for,
    handlers,
    insert_if_absent,
    metadata,
    now,
)
from backend.enums import AttemptState

TABLES = {
    "handlers",
    "customers",
    "earlier_claims",
    "policies",
    "claims",
    "labeled_set_claims",
    "expected_decisions",
    "attempts",
    "calculations",
    "decisions",
    "payments",
    "setting_changes",
    "steps",
    "sessions",
    "sign_in_failures",
    "runs",
    "run_claims",
    "worker",
}


def test_every_table_is_created_on_sqlite(engine):
    assert set(inspect(engine).get_table_names()) == TABLES


def test_postgres_puts_the_tables_in_schema_app():
    engine = engine_for("postgresql://user:secret@db.example.com:5432/insureco")
    options = engine.get_execution_options()
    assert options["schema_translate_map"] == {None: SCHEMA}
    assert engine.dialect.driver == "psycopg"
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 4
    assert engine.pool._max_overflow == 0
    assert engine.pool._timeout == 120


def test_every_table_is_created_in_schema_app_on_postgres():
    engine = engine_for("postgresql://user:secret@db.example.com:5432/insureco")
    translate = engine.get_execution_options()["schema_translate_map"]
    for table in metadata.sorted_tables:
        ddl = CreateTable(table).compile(
            dialect=postgresql.dialect(),
            schema_translate_map=translate,
            render_schema_translate=True,
        )
        assert str(ddl).lstrip().startswith(f"CREATE TABLE app.{table.name} ")


def test_the_unclosed_attempt_index_is_partial_on_postgres():
    index = next(
        i for i in attempts.indexes if i.name == "one_unclosed_attempt_per_claim"
    )
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert "UNIQUE INDEX" in ddl
    assert "WHERE state = 'unclosed'" in ddl


def test_a_claim_cannot_have_two_unclosed_attempts(db, add_claim):
    claim_id = add_claim()
    attempt = {
        "claim_id": claim_id,
        "state": AttemptState.UNCLOSED,
        "agent_version": "v1",
        "trace_id": "t",
        "started_at": now(),
    }
    db.execute(insert(attempts).values(number=1, **attempt))
    with pytest.raises(IntegrityError):
        db.execute(insert(attempts).values(number=2, **attempt))


def test_the_database_is_named_local_without_a_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert database_name() == "local"
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@host/insureco")
    assert database_name() == "insureco"


def test_times_come_back_in_utc_on_sqlite(db, add_claim):
    db.execute(
        insert(attempts).values(
            claim_id=add_claim(),
            number=1,
            state=AttemptState.UNCLOSED,
            agent_version="v1",
            trace_id="t",
            started_at=now(),
        )
    )
    started = db.execute(select(attempts.c.started_at)).scalar_one()
    assert started.tzinfo == UTC


def test_a_state_outside_its_enumeration_is_refused(db, add_claim):
    with pytest.raises(IntegrityError):
        db.execute(
            insert(attempts).values(
                claim_id=add_claim(),
                number=1,
                state="lost",
                agent_version="v1",
                trace_id="t",
                started_at=now(),
            )
        )


def test_insert_if_absent_skips_only_a_known_key(db):
    dana = {
        "handler_id": "HND-01",
        "name": "Dana",
        "email": "dana@example.com",
        "role": "Handler",
        "can_sign_off_over_limit": True,
    }
    assert insert_if_absent(db, handlers, [dana]) == 1
    assert insert_if_absent(db, handlers, [dana]) == 0
    with pytest.raises(IntegrityError):
        insert_if_absent(db, handlers, [{**dana, "handler_id": "HND-09"}])


def test_metadata_holds_only_the_apps_tables():
    assert set(metadata.tables) == TABLES


def test_the_apps_engine_keeps_a_pool_of_4_locally(monkeypatch):
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    engine = engine_for("postgresql://u:p@db.example.com:5432/insureco")

    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 4


def test_the_apps_engine_keeps_no_connections_on_lambda(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "insureco-dev-app")
    engine = engine_for("postgresql://u:p@db.example.com:5432/insureco")

    assert isinstance(engine.pool, NullPool)
    assert event.contains(engine, "do_connect", _connect_to_postgres)
