"""Setting handlers' passwords: `insureco set-password` and the seed's password."""

import io

import pytest
from sqlalchemy import select

from backend import database
from backend.database import handlers
from backend.passwords import verify
from backend.seed import seed_passwords
from insureco.cli import main
from tests.backend.conftest import PASSWORD


def password_hashes(engine) -> dict[str, str | None]:
    with engine.connect() as db:
        query = select(handlers.c.handler_id, handlers.c.password_hash)
        return {row[0]: row[1] for row in db.execute(query)}


@pytest.fixture
def seeded_file(local_file, monkeypatch):
    """The local SQLite file, seeded, with no seed password."""
    monkeypatch.delenv("HANDLER_SEED_PASSWORD", raising=False)
    main(["seed"])
    return database.engine()


def type_in(monkeypatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_seeded_handlers_cant_sign_in(seeded_file):
    assert set(password_hashes(seeded_file).values()) == {None}


def test_set_password_from_stdin_lets_a_handler_sign_in(
    seeded_file, monkeypatch, capsys
):
    type_in(monkeypatch, f"{PASSWORD}\n")
    main(["set-password", "HND-03"])
    assert "Set the password for HND-03" in capsys.readouterr().out
    hashes = password_hashes(seeded_file)
    assert verify(hashes["HND-03"], PASSWORD)
    assert hashes["HND-01"] is None


def test_set_password_prompts_twice_on_a_terminal(seeded_file, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda _: PASSWORD)
    main(["set-password", "HND-02"])
    assert verify(password_hashes(seeded_file)["HND-02"], PASSWORD)


def test_two_different_passwords_on_a_terminal_set_nothing(seeded_file, monkeypatch):
    typed = iter([PASSWORD, "a different long password"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("getpass.getpass", lambda _: next(typed))
    with pytest.raises(SystemExit, match="the two passwords differ"):
        main(["set-password", "HND-02"])
    assert password_hashes(seeded_file)["HND-02"] is None


def test_a_short_password_is_refused(seeded_file, monkeypatch):
    type_in(monkeypatch, "short\n")
    with pytest.raises(SystemExit, match="at least 12 characters"):
        main(["set-password", "HND-03"])
    assert password_hashes(seeded_file)["HND-03"] is None


def test_an_unknown_handler_is_refused(seeded_file, monkeypatch):
    type_in(monkeypatch, f"{PASSWORD}\n")
    with pytest.raises(SystemExit, match="no handler HND-99"):
        main(["set-password", "HND-99"])


def test_seed_sets_every_password_from_the_variable(local_file, monkeypatch, capsys):
    monkeypatch.setenv("HANDLER_SEED_PASSWORD", PASSWORD)
    main(["seed"])
    assert "Set 3 handlers' passwords" in capsys.readouterr().out
    hashes = password_hashes(database.engine())
    assert all(verify(hashed, PASSWORD) for hashed in hashes.values())


def test_seed_refuses_a_short_seed_password(local_file, monkeypatch):
    monkeypatch.setenv("HANDLER_SEED_PASSWORD", "short")
    with pytest.raises(SystemExit, match="at least 12 characters"):
        main(["seed"])


def test_the_seed_password_is_only_for_the_local_database(monkeypatch):
    monkeypatch.setenv("HANDLER_SEED_PASSWORD", PASSWORD)
    engine = database.engine_for("postgresql://user:secret@db.example.com/insureco")
    with pytest.raises(ValueError, match="only sets passwords on the local database"):
        seed_passwords(engine)
