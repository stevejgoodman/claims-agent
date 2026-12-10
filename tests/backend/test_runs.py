"""Requesting runs: a dispatch's claims, an evaluation's copies, one run at a time,
the offline worker and stale runs."""

from datetime import timedelta

import pytest
from sqlalchemy import Engine, insert, select, update
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex

from backend import runs as runs_module
from backend.database import (
    claims,
    labeled_set_claims,
    now,
    run_claims,
    runs,
    worker,
)
from backend.enums import (
    AttemptState,
    DecisionKind,
    LabeledSet,
    PaymentState,
    Route,
    RunKind,
    RunStatus,
)
from backend.places import queue
from backend.worker import seen, worker_status
from tests.backend.builders import (
    add_attempt,
    add_decision,
    add_payment,
    add_run,
    worker_seen,
)


@pytest.fixture
def worker_online(seeded: Engine) -> None:
    with seeded.begin() as db:
        worker_seen(db, now())


def dispatch(browser, claim_agents=5):
    return browser.post("/api/dispatches", json={"claim_agents": claim_agents})


def evaluate(browser, labeled_set="A", tiny=False, claim_agents=5):
    body = {"labeled_set": labeled_set, "tiny": tiny, "claim_agents": claim_agents}
    return browser.post("/api/evaluations", json=body)


def claims_of(seeded, run_id: int) -> list[str]:
    query = (
        select(run_claims.c.claim_id)
        .where(run_claims.c.run_id == run_id)
        .order_by(run_claims.c.position)
    )
    with seeded.connect() as db:
        return list(db.execute(query).scalars())


def queue_ids(seeded) -> list[str]:
    with seeded.connect() as db:
        return [row.claim_id for row in db.execute(queue())]


def members(seeded, labeled_set: LabeledSet, tiny: bool = False) -> list[str]:
    query = (
        select(claims.c.claim_id)
        .join(labeled_set_claims, labeled_set_claims.c.claim_id == claims.c.claim_id)
        .where(labeled_set_claims.c.labeled_set == labeled_set)
        .order_by(claims.c.submitted_on, claims.c.claim_id)
    )
    if tiny:
        query = query.where(labeled_set_claims.c.tiny)
    with seeded.connect() as db:
        return list(db.execute(query).scalars())


# --- A dispatch's claims ---


def test_a_dispatch_takes_every_waiting_claim_oldest_first(
    signed_in, seeded, worker_online
):
    response = dispatch(signed_in, claim_agents=7)
    assert response.status_code == 202
    run = response.json()
    assert run["kind"] == RunKind.DISPATCH
    assert run["status"] == RunStatus.REQUESTED
    assert run["claim_agents"] == 7
    assert run["started_by"] == "Dana Whitfield"
    assert run["route"] is None
    chosen = claims_of(seeded, run["run_id"])
    assert sorted(chosen) == sorted(queue_ids(seeded))
    with seeded.connect() as db:
        query = select(claims.c.claim_id, claims.c.submitted_on).where(
            claims.c.claim_id.in_(chosen)
        )
        submitted = {row.claim_id: row.submitted_on for row in db.execute(query)}
    assert chosen == sorted(chosen, key=lambda c: (submitted[c], c))
    assert len(set(submitted.values())) < len(chosen), "the seed has ties to break"


def test_a_dispatch_leaves_out_claims_that_are_done(signed_in, seeded, worker_online):
    first, decided, held, left, failed_once, unclosed, *_ = queue_ids(seeded)
    with seeded.begin() as db:
        attempt = add_attempt(db, decided, 1, AttemptState.DECIDED)
        add_decision(db, decided, attempt, DecisionKind.DECLINE)
        attempt = add_attempt(db, held, 1, AttemptState.DECIDED)
        add_decision(db, held, attempt, DecisionKind.APPROVE, payout=1500.0)
        add_payment(db, held, PaymentState.HELD)
        add_attempt(db, left, 1, AttemptState.FAILED)
        add_attempt(db, left, 2, AttemptState.FAILED)
        add_attempt(db, failed_once, 1, AttemptState.FAILED)
        add_attempt(db, unclosed, 1, AttemptState.UNCLOSED)
    chosen = claims_of(seeded, dispatch(signed_in).json()["run_id"])
    assert first in chosen
    assert failed_once in chosen
    assert unclosed in chosen
    assert {decided, held, left}.isdisjoint(chosen)
    assert len(chosen) == 50 - 3


def test_a_dispatch_never_takes_a_copy(signed_in, seeded, worker_online, copy_of):
    copy_id = copy_of(queue_ids(seeded)[0])
    with seeded.begin() as db:
        db.execute(update(runs).values(status=RunStatus.FINISHED))
    assert copy_id not in claims_of(seeded, dispatch(signed_in).json()["run_id"])


def test_an_empty_queue_gets_a_409(signed_in, seeded, worker_online):
    with seeded.begin() as db:
        for claim_id in queue_ids(seeded):
            attempt = add_attempt(db, claim_id, 1, AttemptState.DECIDED)
            add_decision(db, claim_id, attempt, DecisionKind.REFER)
    response = dispatch(signed_in)
    assert response.status_code == 409
    assert response.json()["detail"] == runs_module.NOTHING_TO_DISPATCH


@pytest.mark.parametrize("count", [0, 26])
def test_a_claim_agent_count_outside_1_to_25_gets_a_422(
    signed_in, worker_online, count
):
    assert dispatch(signed_in, claim_agents=count).status_code == 422
    assert evaluate(signed_in, claim_agents=count).status_code == 422


# --- An evaluation's copies ---


@pytest.mark.parametrize(
    ("labeled_set", "tiny", "size"),
    [
        (LabeledSet.A, False, 50),
        (LabeledSet.A, True, 10),
        (LabeledSet.B, False, 50),
        (LabeledSet.B, True, 10),
        (LabeledSet.SECURITY, False, 1),
    ],
)
@pytest.mark.usefixtures("worker_online")
def test_an_evaluation_copies_each_claim_in_order(
    signed_in, seeded, labeled_set, tiny, size
):
    response = evaluate(signed_in, labeled_set, tiny)
    assert response.status_code == 202
    run = response.json()
    assert run["kind"] == RunKind.EVALUATION
    assert run["labeled_set"] == labeled_set
    assert run["tiny"] is tiny
    run_id = run["run_id"]
    originals = members(seeded, labeled_set, tiny)
    assert len(originals) == size
    assert claims_of(seeded, run_id) == [f"{c}-E{run_id}" for c in originals]
    with seeded.connect() as db:
        query = select(claims).where(claims.c.run_id == run_id)
        copies = {row["source_claim_id"]: row for row in db.execute(query).mappings()}
        query = select(claims).where(claims.c.claim_id.in_(originals))
        for original in db.execute(query).mappings():
            copy = copies[original["claim_id"]]
            assert copy["claim_id"] == f"{original['claim_id']}-E{run_id}"
            assert copy["policy_id"] == original["policy_id"]
            assert copy["customer_id"] == original["customer_id"]
            assert copy["story"] == original["story"]
    copy_ids = {copy["claim_id"] for copy in copies.values()}
    assert copy_ids.isdisjoint(queue_ids(seeded))
    assert len(queue_ids(seeded)) == 50


def test_a_labeled_set_with_no_tiny_claims_gets_a_409(signed_in, seeded, worker_online):
    with seeded.begin() as db:
        db.execute(update(labeled_set_claims).values(tiny=False))
    response = evaluate(signed_in, "B", tiny=True)
    assert response.status_code == 409
    assert response.json()["detail"] == runs_module.NOTHING_TO_EVALUATE


def test_the_security_set_has_no_tiny_subset(signed_in, worker_online):
    response = evaluate(signed_in, "security", tiny=True)
    assert response.status_code == 422
    assert response.json()["detail"] == "The security set has no tiny subset."


# --- One at a time ---


@pytest.mark.parametrize(
    ("active", "message"),
    [
        ((RunKind.DISPATCH, RunStatus.RUNNING), "A dispatch is running."),
        ((RunKind.EVALUATION, RunStatus.REQUESTED), "An evaluation is requested."),
    ],
)
def test_a_start_while_a_run_is_active_gets_a_409_naming_it(
    signed_in, seeded, worker_online, active, message
):
    with seeded.begin() as db:
        add_run(db, *active)
    for response in (dispatch(signed_in), evaluate(signed_in)):
        assert response.status_code == 409
        assert response.json()["detail"] == message


def test_a_second_click_gets_a_409(signed_in, worker_online):
    assert dispatch(signed_in).status_code == 202
    response = evaluate(signed_in)
    assert response.status_code == 409
    assert response.json()["detail"] == "A dispatch is requested."


def test_finished_and_stopped_runs_dont_block_a_start(signed_in, seeded, worker_online):
    with seeded.begin() as db:
        add_run(db, status=RunStatus.FINISHED)
        add_run(db, status=RunStatus.STOPPED)
    assert dispatch(signed_in).status_code == 202


def test_two_active_runs_are_refused_by_the_database(seeded):
    with seeded.begin() as connection:
        add_run(connection, status=RunStatus.REQUESTED)
    with pytest.raises(IntegrityError), seeded.begin() as connection:
        add_run(connection, status=RunStatus.RUNNING)


def test_the_index_has_its_where_on_postgres():
    (index,) = [i for i in runs.indexes if i.name == "one_active_run"]
    ddl = str(CreateIndex(index).compile(dialect=postgresql.dialect()))
    assert ddl.startswith("CREATE UNIQUE INDEX one_active_run ON runs")
    assert "WHERE status IN ('requested', 'running')" in ddl


def test_a_run_that_wins_a_simultaneous_start_is_named(
    signed_in, seeded, worker_online, monkeypatch
):
    # Another start slips in between the check and the insert
    real_active_run = runs_module.active_run
    checks = iter([None])

    def racing(db):
        found = next(checks, "real")
        if found is None:
            db.execute(
                insert(runs).values(
                    kind=RunKind.EVALUATION,
                    status=RunStatus.REQUESTED,
                    started_by="HND-02",
                    claim_agents=3,
                    requested_at=now(),
                    heartbeat_at=now(),
                )
            )
            return None
        return real_active_run(db)

    monkeypatch.setattr(runs_module, "active_run", racing)
    response = dispatch(signed_in)
    assert response.status_code == 409
    assert response.json()["detail"] == "An evaluation is requested."


# --- The worker, and stale runs ---


@pytest.mark.parametrize("seconds_ago", [31, None])
def test_an_offline_worker_gets_a_409(signed_in, seeded, seconds_ago):
    if seconds_ago:
        with seeded.begin() as db:
            worker_seen(db, now() - timedelta(seconds=seconds_ago))
    for response in (dispatch(signed_in), evaluate(signed_in)):
        assert response.status_code == 409
        assert response.json()["detail"] == (
            "The agent worker isn't running. Start it with `insureco worker`."
        )


def test_a_worker_seen_29_seconds_ago_is_online(signed_in, seeded):
    with seeded.begin() as db:
        worker_seen(db, now() - timedelta(seconds=29))
    assert dispatch(signed_in).status_code == 202


@pytest.mark.parametrize("status", [RunStatus.RUNNING, RunStatus.REQUESTED])
def test_a_run_with_a_stale_heartbeat_is_stopped_at_the_next_start(
    signed_in, seeded, worker_online, status
):
    with seeded.begin() as db:
        stale = add_run(db, status=status, heartbeat_at=now() - timedelta(seconds=61))
    response = dispatch(signed_in)
    assert response.status_code == 202
    with seeded.connect() as db:
        row = db.execute(select(runs).where(runs.c.run_id == stale)).mappings().one()
    assert row["status"] == RunStatus.STOPPED
    assert row["ended_at"] is not None


def test_a_refused_start_still_stops_a_stale_run(signed_in, seeded):
    with seeded.begin() as db:
        stale = add_run(db, heartbeat_at=now() - timedelta(seconds=61))
    assert dispatch(signed_in).status_code == 409
    with seeded.connect() as db:
        status = db.execute(select(runs.c.status).where(runs.c.run_id == stale))
        assert status.scalar_one() == RunStatus.STOPPED


def test_any_other_integrity_error_isnt_called_busy(seeded):
    with seeded.begin() as db, pytest.raises(IntegrityError):
        runs_module.new_run(db, "HND-99", {"kind": "dispatch", "claim_agents": 5})


def test_the_worker_is_seen_on_each_poll(seeded):
    with seeded.begin() as db:
        seen(db, Route.DIRECT)
        seen(db, Route.GATEWAY)
        rows = db.execute(select(worker)).mappings().all()
        status = worker_status(db)
    assert len(rows) == 1
    assert status.route == Route.GATEWAY
    assert status.online


def test_a_run_with_a_fresh_heartbeat_is_left_alone(signed_in, seeded, worker_online):
    with seeded.begin() as db:
        add_run(db, heartbeat_at=now() - timedelta(seconds=59))
    assert dispatch(signed_in).status_code == 409


def test_starting_a_run_needs_a_session(browser, worker_online):
    assert dispatch(browser).status_code == 401
