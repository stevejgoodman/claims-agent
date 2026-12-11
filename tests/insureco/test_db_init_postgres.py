"""db-init against a real Postgres with pgvector, skipped unless one is given.

Set TEST_POSTGRES_URL to a superuser's URL, for example
postgresql://postgres:pw@localhost:5432/postgres, with the `vector` extension
available (the pgvector/pgvector:pg17 image has it). The test makes its own database
and removes it and the three roles afterwards, so use a throwaway server.
"""

import os
import uuid

import psycopg
import pytest
from psycopg import errors, sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from insureco import db_init
from insureco.db_init import APP, MEMORY, ROLES, run_db_init

URL = os.environ.get("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL is not set")
AGENT = db_init.AGENT


@pytest.fixture
def admin_url(monkeypatch):
    name = f"dbinit_{uuid.uuid4().hex[:8]}"
    assert URL
    with psycopg.connect(URL, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    # No TLS in the test server; the real URLs' sslmode is checked in the unit tests.
    monkeypatch.setattr(db_init, "connect", psycopg.connect)
    yield make_conninfo(URL, dbname=name)
    with psycopg.connect(URL, autocommit=True) as connection:
        connection.execute(
            sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
        )
        for role in ROLES:
            connection.execute(
                sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role))
            )


def as_role(admin_url: str, secrets, role: str) -> psycopg.Connection:
    admin = conninfo_to_dict(admin_url)
    role_url = secrets.values[f"insureco-dev/database/{role}"]
    parts = conninfo_to_dict(role_url)
    return psycopg.connect(
        host=admin["host"],
        port=admin["port"],
        dbname=admin["dbname"],
        user=role,
        password=parts["password"],
        autocommit=True,
    )


def catalog(admin_url: str) -> list:
    with psycopg.connect(admin_url) as connection:
        return connection.execute(
            """
            SELECT 'role', rolname, rolpassword, rolconfig::text FROM pg_roles
              WHERE rolname LIKE 'insureco\\_%'
            UNION ALL
            SELECT 'schema', nspname, nspowner::regrole::text, nspacl::text
              FROM pg_namespace WHERE nspname IN ('app', 'agent', 'public')
            ORDER BY 1, 2
            """
        ).fetchall()


def test_a_second_run_changes_nothing(admin_url, secrets):
    run_db_init(admin_url, secrets, "dev")
    first = catalog(admin_url), dict(secrets.versions)

    second = run_db_init(admin_url, secrets, "dev")

    assert (catalog(admin_url), secrets.versions) == first
    assert second.changes == []


def test_search_paths(admin_url, secrets):
    run_db_init(admin_url, secrets, "dev")

    paths = {}
    for role in ROLES:
        with as_role(admin_url, secrets, role) as connection:
            row = connection.execute("SHOW search_path").fetchone()
            assert row
            paths[role] = row[0]
    assert paths == {
        APP: "app",
        AGENT: "agent, public",
        MEMORY: "agent, public",
    }


def test_the_app_owns_app_and_cannot_use_agent(admin_url, secrets):
    run_db_init(admin_url, secrets, "dev")

    with as_role(admin_url, secrets, APP) as connection:
        connection.execute("CREATE TABLE claims (id int)")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("CREATE TABLE agent.nope (id int)")


def test_the_agent_owns_agent_with_vectors_and_cannot_touch_app(admin_url, secrets):
    run_db_init(admin_url, secrets, "dev")
    with as_role(admin_url, secrets, APP) as connection:
        connection.execute("CREATE TABLE claims (id int)")

    with as_role(admin_url, secrets, AGENT) as connection:
        connection.execute("CREATE TABLE store_vectors (id int, e vector(1536))")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("SELECT * FROM app.claims")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("CREATE TABLE app.nope (id int)")


def test_memory_reads_only_the_store_tables_once_they_exist(admin_url, secrets):
    first = run_db_init(admin_url, secrets, "dev")
    assert len(first.notes) == 2
    with as_role(admin_url, secrets, AGENT) as connection:
        connection.execute("CREATE TABLE store (key text)")
        connection.execute("CREATE TABLE store_vectors (id int, e vector(1536))")
        connection.execute("CREATE TABLE checkpoints (thread_id text)")

    second = run_db_init(admin_url, secrets, "dev")

    assert second.notes == []
    with as_role(admin_url, secrets, MEMORY) as connection:
        assert connection.execute("SELECT * FROM agent.store").fetchall() == []
        assert connection.execute("SELECT * FROM agent.store_vectors").fetchall() == []
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("SELECT * FROM agent.checkpoints")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("INSERT INTO agent.store VALUES ('k')")
        with pytest.raises(errors.InsufficientPrivilege):
            connection.execute("CREATE TABLE agent.nope (id int)")
