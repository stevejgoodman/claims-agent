"""Handler sign-in: passwords, sessions, the lockout and sign-out."""

import hashlib
from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import Connection, insert, select, update
from sqlalchemy.dialects import postgresql

from backend import passwords
from backend.database import handlers, now, sessions, sign_in_failures
from backend.main import app
from backend.passwords import DUMMY_HASH, needs_rehash
from backend.sessions import SESSION_COOKIE
from backend.sign_in import WRONG, take_turns
from tests.backend.conftest import DANA, ORIGIN, PASSWORD


def sign_in(browser, email=DANA, password=PASSWORD):
    return browser.post("/api/sign-in", json={"email": email, "password": password})


def test_signing_in_sets_a_session_cookie_and_names_the_handler(browser, seeded):
    response = sign_in(browser)
    assert response.status_code == 200
    assert response.json()["name"] == "Dana Whitfield"
    cookie = response.headers["set-cookie"]
    assert f"{SESSION_COOKIE}=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert "Secure" not in cookie
    me = browser.get("/api/me")
    assert me.status_code == 200
    assert me.json()["handler_id"] == "HND-01"
    token = browser.cookies[SESSION_COOKIE]
    with seeded.connect() as db:
        stored = db.execute(select(sessions.c.token_hash)).scalar_one()
    assert stored == hashlib.sha256(token.encode()).hexdigest()


def test_the_email_is_matched_whatever_its_case(browser):
    assert sign_in(browser, email=f"  {DANA.upper()} ").status_code == 200


@pytest.mark.parametrize(
    ("email", "password"),
    [(DANA, "not the password at all"), ("nobody@insureco.example", PASSWORD)],
)
def test_a_wrong_password_or_unknown_email_gets_the_same_401(
    browser, seeded, email, password
):
    response = sign_in(browser, email, password)
    assert response.status_code == 401
    assert response.json()["detail"] == WRONG
    assert SESSION_COOKIE not in browser.cookies
    with seeded.connect() as db:
        failures = db.execute(select(sign_in_failures.c.email)).scalars().all()
    assert failures == [email]


@pytest.mark.parametrize("email", ["nobody@insureco.example", DANA])
def test_an_unknown_email_or_a_lock_is_still_checked_against_a_hash(
    browser, seeded, monkeypatch, email
):
    if email == DANA:
        add_failures(seeded, [5, 4, 3, 2, 1])
    checked = []

    class Spying(PasswordHasher):
        def verify(self, hash, password):  # noqa: A002 - argon2's own name
            checked.append(hash)
            return super().verify(hash, password)

    monkeypatch.setattr(passwords, "hasher", Spying())
    assert sign_in(browser, email=email).status_code == 401
    assert checked == [DUMMY_HASH]


def test_a_handler_with_no_password_cant_sign_in(browser, seeded):
    with seeded.begin() as db:
        db.execute(update(handlers).values(password_hash=None))
    assert sign_in(browser).status_code == 401


def test_five_failures_lock_the_email(browser, seeded):
    for _ in range(5):
        assert sign_in(browser, password="not the password at all").status_code == 401
    response = sign_in(browser)
    assert response.status_code == 401
    assert response.json()["detail"] == WRONG
    with seeded.connect() as db:
        failures = db.execute(select(sign_in_failures)).all()
    assert len(failures) == 5


def add_failures(seeded, minutes_ago: list[int]) -> None:
    with seeded.begin() as db:
        db.execute(
            insert(sign_in_failures),
            [
                {"email": DANA, "failed_at": now() - timedelta(minutes=m)}
                for m in minutes_ago
            ],
        )


def test_the_lock_lasts_15_minutes_from_the_fifth_failure(browser, seeded):
    add_failures(seeded, [18, 17, 16, 15, 14])
    assert sign_in(browser).status_code == 401


def test_the_email_works_again_once_15_minutes_have_passed(browser, seeded):
    add_failures(seeded, [20, 19, 18, 17, 16])
    assert sign_in(browser).status_code == 200
    with seeded.connect() as db:
        assert db.execute(select(sign_in_failures)).all() == []


def test_five_failures_spread_over_more_than_15_minutes_dont_lock(browser, seeded):
    add_failures(seeded, [30, 20, 10, 5, 1])
    assert sign_in(browser).status_code == 200


def test_a_session_12_hours_old_has_expired(signed_in, seeded):
    with seeded.begin() as db:
        db.execute(update(sessions).values(expires_at=now() - timedelta(seconds=1)))
    response = signed_in.get("/api/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Please sign in again."


def test_a_session_lasts_12_hours_and_using_it_doesnt_extend_it(signed_in, seeded):
    with seeded.connect() as db:
        before = db.execute(select(sessions)).mappings().one()
    assert before["expires_at"] - before["created_at"] == timedelta(hours=12)
    signed_in.get("/api/me")
    with seeded.connect() as db:
        after = db.execute(select(sessions.c.expires_at)).scalar_one()
    assert after == before["expires_at"]


@pytest.mark.parametrize("cookie", [None, "an-unknown-token"])
def test_a_missing_or_unknown_session_gets_a_401(browser, cookie):
    if cookie:
        browser.cookies.set(SESSION_COOKIE, cookie, domain="localhost.local")
    response = browser.get("/api/me")
    assert response.status_code == 401
    assert response.json()["detail"] == "Please sign in again."


def test_signing_out_ends_the_session(signed_in, seeded):
    token = signed_in.cookies[SESSION_COOKIE]
    response = signed_in.post("/api/sign-out")
    assert response.status_code == 204
    with seeded.connect() as db:
        assert db.execute(select(sessions)).all() == []
    signed_in.cookies.set(SESSION_COOKIE, token, domain="localhost.local")
    assert signed_in.get("/api/me").status_code == 401


def test_signing_out_without_a_session_is_fine(browser):
    assert browser.post("/api/sign-out").status_code == 204


def test_a_hash_with_older_parameters_is_rehashed_on_sign_in(browser, seeded):
    old = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(PASSWORD)
    with seeded.begin() as db:
        db.execute(
            update(handlers)
            .where(handlers.c.handler_id == "HND-01")
            .values(password_hash=old)
        )
    assert sign_in(browser).status_code == 200
    with seeded.connect() as db:
        query = select(handlers.c.password_hash).where(
            handlers.c.handler_id == "HND-01"
        )
        new = db.execute(query).scalar_one()
    assert new != old
    assert not needs_rehash(new)


def test_the_cookie_is_secure_off_localhost(on_seeded, passwords):
    with TestClient(
        app, base_url="http://claims.example.com", headers={"Origin": ORIGIN}
    ) as remote:
        response = sign_in(remote)
    assert response.status_code == 200
    assert "Secure" in response.headers["set-cookie"]


def test_failures_older_than_they_can_count_are_cleared(browser, seeded):
    add_failures(seeded, [45, 31])
    sign_in(browser, password="not the password at all")
    with seeded.connect() as db:
        assert len(db.execute(select(sign_in_failures)).all()) == 1


def test_signing_in_clears_out_expired_sessions(browser, seeded):
    with seeded.begin() as db:
        db.execute(
            insert(sessions).values(
                token_hash="old",
                handler_id="HND-02",
                created_at=now() - timedelta(hours=13),
                expires_at=now() - timedelta(hours=1),
            )
        )
    sign_in(browser)
    with seeded.connect() as db:
        hashes = db.execute(select(sessions.c.token_hash)).scalars().all()
    assert "old" not in hashes
    assert len(hashes) == 1


def test_postgres_sign_ins_for_one_email_take_turns():
    postgres = MagicMock(spec=Connection)
    postgres.dialect = postgresql.dialect()
    take_turns(postgres, DANA)
    (statement,) = postgres.execute.call_args.args
    compiled = str(statement.compile(dialect=postgresql.dialect()))
    assert "pg_advisory_xact_lock(hashtext(" in compiled


def test_sqlite_sign_ins_need_no_lock(seeded):
    with seeded.connect() as db:
        take_turns(db, DANA)
