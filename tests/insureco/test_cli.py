import pytest

from insureco import cli
from insureco.db_init import Result


def test_db_init_without_an_admin_url_exits_and_touches_nothing(monkeypatch):
    monkeypatch.delenv("ADMIN_DATABASE_URL", raising=False)
    monkeypatch.setattr(cli, "SecretsManager", lambda: pytest.fail("reached AWS"))
    monkeypatch.setattr(cli, "run_db_init", lambda *a, **k: pytest.fail("ran"))

    with pytest.raises(SystemExit) as error:
        cli.main(["db-init"])

    assert "ADMIN_DATABASE_URL" in str(error.value)


def test_db_init_passes_the_flags_and_prints_what_changed(monkeypatch, capsys):
    calls = []
    monkeypatch.setenv("ADMIN_DATABASE_URL", "postgresql://m:p@h/insureco")
    monkeypatch.setattr(cli, "SecretsManager", lambda: "secrets")
    monkeypatch.setattr(
        cli,
        "run_db_init",
        lambda *a, **k: calls.append((a, k)) or Result([], ["agent.store waits"]),
    )

    cli.main(["db-init", "--rotate", "--env", "dev"])

    assert calls == [
        (("postgresql://m:p@h/insureco", "secrets", "dev"), {"rotate": True})
    ]
    output = capsys.readouterr().out
    assert "Nothing changed." in output
    assert "Note: agent.store waits" in output
