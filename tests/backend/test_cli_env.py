"""`seed`, `set-password` and `reset` with --env: the deployed database's URL."""

import pytest
from botocore.exceptions import ClientError

from backend import cli as app_cli
from insureco.cli import main

DEPLOYED = (
    "postgresql://insureco_app:pw@db.example.com:5432/insureco"
    "?sslmode=verify-full&sslrootcert=/elsewhere/global-bundle.pem"
)


class FakeSecrets:
    def __init__(self, value: str | None) -> None:
        self.value, self.names = value, []

    def read(self, name: str) -> str | None:
        self.names.append(name)
        return self.value


@pytest.fixture
def deployed(monkeypatch, tmp_path):
    """The deployed app database's secret, and the engines asked for, by URL. Each
    engine is a SQLite file, since tests never reach Postgres."""
    secrets, urls = FakeSecrets(DEPLOYED), []
    monkeypatch.setattr(app_cli, "SecretsManager", lambda: secrets)
    monkeypatch.setenv("DATABASE_URL", "postgresql://not:this@local/one")
    real_engine_for = app_cli.engine_for

    def engine_for(url):
        urls.append(url)
        return real_engine_for(f"sqlite:///{tmp_path / 'deployed.db'}")

    monkeypatch.setattr(app_cli, "engine_for", engine_for)
    monkeypatch.setattr(app_cli, "seed", lambda engine: {"claims": 0})
    monkeypatch.setattr(app_cli, "seed_passwords", lambda engine: 0)
    return secrets, urls


def test_seed_with_env_uses_the_app_roles_secret_not_database_url(deployed):
    secrets, urls = deployed

    main(["seed", "--env", "dev"])

    assert secrets.names == ["insureco-dev/database/insureco_app"]
    assert urls[0].startswith("postgresql://insureco_app:pw@db.example.com")
    assert "sslrootcert=/elsewhere" not in urls[0]


def test_set_password_with_env_uses_the_deployed_database(deployed, monkeypatch):
    secrets, urls = deployed
    monkeypatch.setattr(app_cli, "read_password", lambda: "a long enough password")
    monkeypatch.setattr(app_cli, "set_password", lambda db, handler, password: True)

    main(["set-password", "HND-01", "--env", "dev"])

    assert secrets.names == ["insureco-dev/database/insureco_app"]
    assert urls[0].startswith("postgresql://insureco_app:pw@db.example.com")


def test_reset_with_env_still_asks_for_the_database_by_name(deployed):
    with pytest.raises(SystemExit, match="--confirm insureco --env dev"):
        main(["reset", "--confirm", "dev", "--env", "dev"])


def test_reset_with_env_and_the_name_drops_the_deployed_tables(deployed, monkeypatch):
    dropped = []
    monkeypatch.setattr(app_cli, "reset", dropped.append)

    main(["reset", "--confirm", "insureco", "--env", "dev"])

    assert len(dropped) == 1
    assert deployed[1][0].startswith("postgresql://insureco_app")


def test_an_empty_secret_says_to_run_db_init(deployed):
    deployed[0].value = None

    with pytest.raises(SystemExit, match="db-init"):
        main(["seed", "--env", "dev"])


def test_a_secret_that_cant_be_read_exits_with_its_name(deployed, monkeypatch):
    def denied(name):
        raise ClientError(
            {"Error": {"Code": "ResourceNotFoundException", "Message": "missing"}},
            "GetSecretValue",
        )

    monkeypatch.setattr(deployed[0], "read", denied)

    with pytest.raises(
        SystemExit, match="can't read insureco-dev/database/insureco_app"
    ):
        main(["seed", "--env", "dev"])
