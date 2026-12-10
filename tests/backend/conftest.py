"""Fixtures for the app's tests: a fresh SQLite database each test, and rows in it."""

from collections.abc import Callable, Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, func, insert, select

from backend import database as database_module
from backend.accounts import set_password
from backend.database import (
    claims,
    customers,
    engine_for,
    labeled_set_claims,
    metadata,
    policies,
    run_claims,
    transaction,
)
from backend.dependencies import database
from backend.enums import LabeledSet, RunKind
from backend.main import app
from backend.places import queue
from backend.seed import seed
from tests.backend.builders import add_run

DIRECT_KEY = "direct-key-for-tests"
GATEWAY_KEY = "gateway-key-for-tests"
ORIGIN = "http://localhost:5173"
PASSWORD = "a long test password"
DANA = "dana.whitfield@insureco.example"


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


@pytest.fixture
def agent_keys() -> dict[str, str]:
    """The two agent keys the app accepts in tests, by route."""
    return {"direct": DIRECT_KEY, "gateway": GATEWAY_KEY}


@pytest.fixture
def seeded(engine) -> Engine:
    """The database seeded from data/."""
    seed(engine)
    return engine


@pytest.fixture
def on_seeded(seeded, monkeypatch) -> Iterator[None]:
    """The app working on the seeded database, with both agent keys and the dev
    server's origin set, and not deployed."""
    monkeypatch.setenv("AGENT_DIRECT_KEY", DIRECT_KEY)
    monkeypatch.setenv("AGENT_GATEWAY_KEY", GATEWAY_KEY)
    monkeypatch.setenv("APP_ORIGINS", ORIGIN)
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)

    def seeded_database() -> Iterator[Connection]:
        with transaction(seeded) as connection:
            yield connection

    app.dependency_overrides[database] = seeded_database
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client(on_seeded) -> Iterator[TestClient]:
    """The agent's side: the app with the direct agent key on every request."""
    with TestClient(app, headers={"X-API-Key": DIRECT_KEY}) as test_client:
        yield test_client


@pytest.fixture
def passwords(seeded) -> None:
    """Every seeded handler's password set to PASSWORD."""
    with seeded.begin() as db:
        for handler_id in ("HND-01", "HND-02", "HND-03"):
            set_password(db, handler_id, PASSWORD)


@pytest.fixture
def browser(on_seeded, passwords) -> Iterator[TestClient]:
    """A handler's browser on the pages' origin, on localhost, not signed in."""
    with TestClient(
        app, base_url="http://localhost", headers={"Origin": ORIGIN}
    ) as test_client:
        yield test_client


@pytest.fixture
def signed_in(browser) -> TestClient:
    """The browser signed in as Dana Whitfield, who can sign off over the limit."""
    response = browser.post("/api/sign-in", json={"email": DANA, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return browser


@pytest.fixture
def queued(seeded) -> str:
    """The oldest claim in the queue."""
    with seeded.connect() as db:
        return db.execute(queue()).first().claim_id


@pytest.fixture
def set_b_claim(seeded) -> str:
    """A claim in set B, which is never in the queue."""
    query = select(labeled_set_claims.c.claim_id).where(
        labeled_set_claims.c.labeled_set == LabeledSet.B
    )
    with seeded.connect() as db:
        return db.execute(query).scalars().first()


@pytest.fixture
def start(client) -> Callable[..., dict]:
    """Start or resume an attempt on a claim, returning the attempt."""

    def begin(
        claim_id: str, trace_id: str = "trace-1", run_id: int | None = None
    ) -> dict:
        response = client.post(
            f"/agent/claims/{claim_id}/start",
            json={
                "agent_version": "claim-agent@test",
                "trace_id": trace_id,
                "run_id": run_id,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    return begin


@pytest.fixture
def copy_of(seeded) -> Callable[[str], str]:
    """Make evaluation copies of claims in one running evaluation, made with the
    first copy; return each copy's id. A copy's run is in its `run_id`."""
    evaluation: list[int] = []

    def make(claim_id: str) -> str:
        with seeded.begin() as db:
            if not evaluation:
                evaluation.append(
                    add_run(db, RunKind.EVALUATION, labeled_set=LabeledSet.B)
                )
            run_id = evaluation[0]
            copy_id = f"{claim_id}-E{run_id}"
            original = db.execute(select(claims).where(claims.c.claim_id == claim_id))
            row = dict(original.mappings().one())
            db.execute(
                insert(claims).values(
                    {
                        **row,
                        "claim_id": copy_id,
                        "source_claim_id": claim_id,
                        "run_id": run_id,
                    }
                )
            )
            position = select(func.count()).where(run_claims.c.run_id == run_id)
            db.execute(
                insert(run_claims).values(
                    run_id=run_id,
                    position=db.execute(position).scalar_one(),
                    claim_id=copy_id,
                )
            )
        return copy_id

    return make


@pytest.fixture
def local_file(tmp_path, monkeypatch):
    """Point the app's local SQLite file at a temporary one."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(database_module, "SQLITE_FILE", tmp_path / ".local" / "app.db")
    database_module.engine.cache_clear()
    yield database_module.SQLITE_FILE
    database_module.engine.cache_clear()
