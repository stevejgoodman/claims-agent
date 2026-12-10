from collections.abc import Sequence
from typing import Any

import pytest
from psycopg.conninfo import conninfo_to_dict

from insureco import db_init
from insureco.db_init import ROLES, DbInitError, run_db_init

ADMIN = "postgresql://postgres:pw@db.example.com:5432/insureco?sslmode=verify-full"


class FakeCursor:
    """Records statements and answers the two questions db-init asks."""

    def __init__(self, state: "FakeDatabase") -> None:
        self.state = state
        self.last: list[tuple] = []

    def execute(self, query, parameters: Sequence[Any] = ("",)) -> None:
        text = query if isinstance(query, str) else query.as_string()
        self.state.log.append(text)
        if text.startswith("SELECT rolname"):
            wanted = parameters[0]
            self.last = [(r,) for r in wanted if r in self.state.roles]
        elif text.startswith("SELECT to_regclass"):
            self.last = (
                [(parameters[0],)] if parameters[0] in self.state.tables else [(None,)]
            )
        if text.startswith("CREATE ROLE"):
            self.state.roles.add(text.split('"')[1])

    def fetchall(self):
        return self.last

    def fetchone(self):
        return self.last[0] if self.last else None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeDatabase:
    def __init__(self, tables: set[str] | None = None) -> None:
        self.log: list[str] = []
        self.roles: set[str] = set()
        self.tables = tables or set()
        self.urls: list[str] = []

    def connect(self, url: str):
        self.urls.append(url)
        return self

    def cursor(self):
        return FakeCursor(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def database(monkeypatch):
    fake = FakeDatabase()
    monkeypatch.setattr(db_init, "connect", fake.connect)
    return fake


def test_an_empty_database_gets_roles_schemas_and_filled_secrets(database, secrets):
    result = run_db_init(ADMIN, secrets, "dev")

    assert len([s for s in database.log if s.startswith("CREATE ROLE")]) == 3
    assert "CREATE EXTENSION IF NOT EXISTS vector SCHEMA public" in database.log
    assert any(s.startswith("CREATE SCHEMA IF NOT EXISTS") for s in database.log)
    assert all(value for value in secrets.values.values())
    assert secrets.versions == dict.fromkeys(secrets.versions, 1)
    assert any("wrote the secret" in line for line in result.changes)


def test_search_paths_are_on_the_roles_not_the_urls(database, secrets):
    run_db_init(ADMIN, secrets, "dev")

    assert 'ALTER ROLE "insureco_app" SET search_path = "app"' in database.log
    assert (
        'ALTER ROLE "insureco_agent" SET search_path = "agent", "public"'
        in database.log
    )
    assert all("options=" not in value for value in secrets.values.values())


def test_a_url_verifies_the_server_and_points_at_the_admin_urls_host(database, secrets):
    run_db_init(ADMIN, secrets, "dev")

    for role in ROLES:
        url = secrets.values[f"insureco-dev/database/{role}"]
        parts = conninfo_to_dict(url)
        assert parts["host"] == "db.example.com"
        assert parts["user"] == role
        assert parts["dbname"] == "insureco"
        assert parts["sslmode"] == "verify-full"
        assert parts["sslrootcert"] == str(db_init.CA_BUNDLE)
        assert parts["sslrootcert"].startswith("/")


def test_a_second_run_changes_no_role_and_writes_no_secret(database, secrets):
    run_db_init(ADMIN, secrets, "dev")
    database.log.clear()

    result = run_db_init(ADMIN, secrets, "dev")

    assert not any(s.startswith("CREATE ROLE") for s in database.log)
    assert not any("PASSWORD" in s for s in database.log)
    assert secrets.versions == dict.fromkeys(secrets.versions, 1)
    assert result.changes == []


def test_rotate_changes_every_password_and_rewrites_every_secret(database, secrets):
    run_db_init(ADMIN, secrets, "dev")
    before = dict(secrets.values)
    database.log.clear()

    run_db_init(ADMIN, secrets, "dev", rotate=True)

    assert len([s for s in database.log if "PASSWORD" in s]) == 3
    assert secrets.versions == dict.fromkeys(secrets.versions, 2)
    assert all(secrets.values[name] != before[name] for name in before)


def test_a_filled_secret_for_a_missing_role_recreates_it_with_that_password(
    database, secrets
):
    run_db_init(ADMIN, secrets, "dev")
    database.roles.clear()
    database.log.clear()

    run_db_init(ADMIN, secrets, "dev")

    assert len([s for s in database.log if s.startswith("CREATE ROLE")]) == 3
    assert secrets.versions == dict.fromkeys(secrets.versions, 1)


def test_memory_is_granted_only_the_store_tables_that_exist(monkeypatch, secrets):
    fake = FakeDatabase(tables={"agent.store"})
    monkeypatch.setattr(db_init, "connect", fake.connect)

    result = run_db_init(ADMIN, secrets, "dev")

    grants = [s for s in fake.log if s.startswith("GRANT SELECT")]
    assert grants == ['GRANT SELECT ON agent."store" TO "insureco_memory"']
    assert any("store_vectors" in note for note in result.notes)


def test_an_admin_url_with_no_host_is_refused(database, secrets):
    with pytest.raises(DbInitError):
        run_db_init("postgresql:///insureco", secrets, "dev")

    assert database.log == []


def test_passwords_survive_special_characters_in_a_url():
    url = db_init.role_url("insureco_app", "p@ss/w:rd?", "h", "5432")

    assert db_init.password_of(url) == "p@ss/w:rd?"


def test_a_secret_without_a_password_is_an_error():
    with pytest.raises(DbInitError):
        db_init.password_of("postgresql://insureco_app@h/insureco")


def test_a_failed_secret_write_says_to_rotate_again(database, secrets):
    run_db_init(ADMIN, secrets, "dev")

    def fail(name, value):
        raise OSError("network")

    secrets.write = fail

    with pytest.raises(DbInitError, match="--rotate"):
        run_db_init(ADMIN, secrets, "dev", rotate=True)
