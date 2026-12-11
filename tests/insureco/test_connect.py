from unittest.mock import MagicMock

import psycopg
import pytest
from sqlalchemy import event

from agent import persistence
from backend import database
from insureco import connect as connecting


def test_it_passes_a_30_second_timeout(monkeypatch):
    calls = []
    monkeypatch.setattr(
        psycopg, "connect", lambda *a, **k: calls.append((a, k)) or "connection"
    )

    assert connecting.connect("postgresql://h/db") == "connection"

    assert calls == [(("postgresql://h/db",), {"connect_timeout": 30})]


def test_it_keeps_a_timeout_the_caller_gave(monkeypatch):
    calls = []
    monkeypatch.setattr(psycopg, "connect", lambda *a, **k: calls.append(k))

    connecting.connect("", host="h", connect_timeout=5)

    assert calls == [{"host": "h", "connect_timeout": 5}]


def test_it_retries_once_after_an_operational_error(monkeypatch):
    attempts = []

    def flaky(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise psycopg.OperationalError("waking up")
        return "connection"

    monkeypatch.setattr(psycopg, "connect", flaky)

    assert connecting.connect("postgresql://h/db") == "connection"
    assert len(attempts) == 2


def test_it_raises_the_second_error_and_stops(monkeypatch):
    errors = [psycopg.OperationalError("first"), psycopg.OperationalError("second")]
    attempts = []

    def failing(*args, **kwargs):
        attempts.append(1)
        raise errors[len(attempts) - 1]

    monkeypatch.setattr(psycopg, "connect", failing)

    with pytest.raises(psycopg.OperationalError, match="second"):
        connecting.connect("postgresql://h/db")
    assert len(attempts) == 2


def test_other_errors_are_not_retried(monkeypatch):
    attempts = []

    def broken(*args, **kwargs):
        attempts.append(1)
        raise psycopg.ProgrammingError("bad")

    monkeypatch.setattr(psycopg, "connect", broken)

    with pytest.raises(psycopg.ProgrammingError):
        connecting.connect("postgresql://h/db")
    assert len(attempts) == 1


def test_the_apps_postgres_engine_connects_through_it(monkeypatch):
    seen = []
    monkeypatch.setattr(database, "connect", lambda *a, **k: seen.append(k) or "c")
    engine = database.engine_for("postgresql://u:p@db.example.com:5432/insureco")

    assert event.contains(engine, "do_connect", database._connect_to_postgres)
    opened = database._connect_to_postgres(
        engine.dialect, MagicMock(), (), {"host": "db.example.com"}
    )

    assert opened == "c"
    assert seen == [{"host": "db.example.com"}]


def test_sqlite_has_no_connect_hook(tmp_path):
    engine = database.engine_for(f"sqlite:///{tmp_path / 'a.db'}")

    assert not event.contains(engine, "do_connect", database._connect_to_postgres)


def test_the_workers_pool_has_a_connect_timeout(monkeypatch):
    captured = {}

    class FakePool:
        def __init__(self, url, **kwargs):
            captured.update(kwargs["kwargs"])

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    monkeypatch.setattr(persistence, "ConnectionPool", FakePool)

    with persistence.pool_for("postgresql://u:p@h/insureco"):
        pass

    assert captured["connect_timeout"] == 30
    assert captured["options"] == "-c search_path=agent,public"
