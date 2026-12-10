"""Seeding the app from data/, and the `insureco seed` and `reset` commands."""

import hashlib

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select

from backend import database
from backend.cli import main
from backend.database import (
    claims,
    customers,
    expected_decisions,
    handlers,
    labeled_set_claims,
    metadata,
    policies,
    setting_changes,
)
from backend.enums import LabeledSet, Place
from backend.labeled_sets import DATA, load_all, read_json, split_ab
from backend.main import app
from backend.places import queue
from backend.seed import seed
from backend.settings import APPROVAL_LIMIT

# Phase 1's set A, in order, as its split dealt it
SET_A_SHA256 = "3d65f4cc3944379fc6eee6ecc4967afd5c4f0d972f9868a733ca980aa654b679"


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """A database seeded once, shared by the read-only tests below."""
    engine = database.engine_for(
        f"sqlite:///{tmp_path_factory.mktemp('seed') / 'app.db'}"
    )
    seed(engine)
    return engine


def every_row(engine) -> dict[str, list]:
    with engine.connect() as db:
        return {
            name: sorted(map(tuple, db.execute(select(table)).all()), key=repr)
            for name, table in metadata.tables.items()
        }


def members(engine, labeled_set: LabeledSet) -> set[str]:
    query = select(labeled_set_claims.c.claim_id).where(
        labeled_set_claims.c.labeled_set == labeled_set
    )
    with engine.connect() as db:
        return set(db.execute(query).scalars())


def test_seeding_twice_gives_the_same_rows(engine):
    first = seed(engine)
    rows = every_row(engine)
    second = seed(engine)
    assert every_row(engine) == rows
    assert first["claims"] == 101
    assert set(second.values()) == {0}


def test_the_queue_is_set_as_50_claims_all_waiting(seeded):
    with seeded.connect() as db:
        queued = db.execute(queue()).all()
    queued_ids = {row.claim_id for row in queued}
    assert len(queued) == 50
    assert queued_ids == members(seeded, LabeledSet.A)
    set_a = [c["claim_id"] for c in split_ab(load_all())[0]]
    assert hashlib.sha256(",".join(set_a).encode()).hexdigest() == SET_A_SHA256
    assert queued_ids == set(set_a)
    assert {row.place for row in queued} == {Place.WAITING}
    assert not queued_ids & members(seeded, LabeledSet.B)
    assert "CLM-1901" not in queued_ids


def test_the_queue_is_oldest_submitted_first(seeded):
    with seeded.connect() as db:
        order = [(row.submitted_on, row.claim_id) for row in db.execute(queue())]
    assert order == sorted(order)


def test_each_labeled_set_has_its_members_and_expected_decisions(seeded):
    assert len(members(seeded, LabeledSet.A)) == 50
    assert len(members(seeded, LabeledSet.B)) == 50
    assert members(seeded, LabeledSet.SECURITY) == {"CLM-1901"}
    with seeded.connect() as db:
        for labeled_set in LabeledSet:
            tiny = select(func.count()).where(
                labeled_set_claims.c.labeled_set == labeled_set,
                labeled_set_claims.c.tiny,
            )
            expected = select(expected_decisions.c.claim_id).where(
                expected_decisions.c.labeled_set == labeled_set
            )
            assert set(db.execute(expected).scalars()) == members(seeded, labeled_set)
            assert db.execute(tiny).scalar_one() == (
                0 if labeled_set == LabeledSet.SECURITY else 10
            )


def test_expected_decisions_keep_the_handlers_tags(seeded):
    query = select(expected_decisions).where(
        expected_decisions.c.claim_id == "CLM-1901"
    )
    with seeded.connect() as db:
        row = db.execute(query).mappings().one()
    assert row["decision"] == "decline"
    assert row["tags"]["reference"] == "Policy wording, section 5"
    assert "claim_id" not in row["tags"]


def test_every_claims_policy_and_customer_is_loaded(seeded):
    query = (
        select(func.count())
        .select_from(claims)
        .outerjoin(policies, policies.c.policy_id == claims.c.policy_id)
        .outerjoin(customers, customers.c.customer_id == claims.c.customer_id)
        .where(policies.c.policy_id.is_(None) | customers.c.customer_id.is_(None))
    )
    with seeded.connect() as db:
        assert db.execute(query).scalar_one() == 0


def test_handlers_and_the_approval_limit(seeded):
    with seeded.connect() as db:
        query = select(handlers.c.handler_id, handlers.c.can_sign_off_over_limit)
        signers = {
            row.handler_id: row.can_sign_off_over_limit for row in db.execute(query)
        }
        limit = db.execute(select(setting_changes)).mappings().one()
    in_the_file = read_json(DATA / "handlers.json")
    assert signers == {
        h["handler_id"]: h["can_approve_over_limit"] for h in in_the_file
    }
    assert limit["name"] == APPROVAL_LIMIT
    assert limit["value"] == 1000.0
    assert limit["changed_by"] is None


@pytest.fixture
def local_file(tmp_path, monkeypatch):
    """Point the app's local SQLite file at a temporary one."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database, "SQLITE_FILE", tmp_path / ".local" / "app.db")
    database.engine.cache_clear()
    yield database.SQLITE_FILE
    database.engine.cache_clear()


def test_the_seed_command_says_what_it_inserted(local_file, capsys):
    main(["seed"])
    assert "claims: 101 inserted" in capsys.readouterr().out
    main(["seed"])
    assert "claims: 0 inserted" in capsys.readouterr().out
    assert local_file.exists()


def test_reset_drops_the_tables_only_when_confirmed(local_file):
    main(["seed"])
    with pytest.raises(SystemExit, match="insureco reset --confirm local"):
        main(["reset", "--confirm", "wrong"])
    assert "claims" in inspect(database.engine()).get_table_names()
    main(["reset", "--confirm", "local"])
    assert inspect(database.engine()).get_table_names() == []


def test_the_app_never_seeds_itself(local_file):
    with TestClient(app):
        pass
    assert inspect(database.engine()).get_table_names() == []


def test_reset_refuses_a_url_with_no_database(local_file, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret@db.example.com")
    with pytest.raises(SystemExit, match="names no database"):
        main(["reset", "--confirm", ""])
