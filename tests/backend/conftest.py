"""Fixtures for the app's tests: a fresh SQLite database each test, and rows in it."""

from collections.abc import Callable, Iterator
from datetime import date

import pytest
from sqlalchemy import Connection, Engine, insert

from backend.database import claims, customers, engine_for, metadata, policies


@pytest.fixture
def engine(tmp_path) -> Engine:
    """An empty database with every table, in a file of its own."""
    fresh = engine_for(f"sqlite:///{tmp_path / 'app.db'}")
    metadata.create_all(fresh)
    return fresh


@pytest.fixture
def db(engine) -> Iterator[Connection]:
    """A connection in a transaction, committed when the test ends."""
    with engine.begin() as connection:
        yield connection


@pytest.fixture
def add_claim(db) -> Callable[..., str]:
    """Add a claim with its own customer and policy, returning its id."""
    return lambda claim_id="CLM-0001", **values: insert_claim(db, claim_id, **values)


def insert_claim(db: Connection, claim_id: str, **values) -> str:
    """Insert a claim with its own customer and policy, and return its id."""
    number = claim_id.removeprefix("CLM-")
    customer_id, policy_id = f"CUS-{number}", f"POL-{number}"
    db.execute(
        insert(customers).values(
            customer_id=customer_id,
            name="Test Customer",
            email="test@example.com",
            phone="+1 555 0100",
            date_of_birth=date(1980, 1, 1),
            customer_since=date(2020, 1, 1),
            address={"city": "Newark"},
        )
    )
    db.execute(
        insert(policies).values(
            policy_id=policy_id,
            customer_id=customer_id,
            plan="premium",
            purchased_on=date(2026, 1, 1),
            sold_through="Website",
            status="active",
            add_ons=[],
            trip={"trip_cost": 3000.0},
            travelers=["Test Customer"],
        )
    )
    db.execute(
        insert(claims).values(
            claim_id=claim_id,
            policy_id=policy_id,
            customer_id=customer_id,
            claim_type="baggage",
            submitted_on=date(2026, 6, 1),
            incident_date=date(2026, 5, 20),
            incident_location="Lisbon",
            summary="A bag was stolen",
            story="My bag was stolen.",
            items=[],
            documents=[],
            amount_claimed=200.0,
            **values,
        )
    )
    return claim_id
