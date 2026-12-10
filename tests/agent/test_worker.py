import signal
import threading

import pytest
from langchain_core.exceptions import ModelRateLimitError
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import RetryPolicy
from sqlalchemy import func, select

from agent.dispatcher import work_run
from agent.harness import TRANSIENT, Harness, Models, Outcome
from agent.persistence import Persistence
from agent.worker import Worker
from backend.database import attempts, runs
from backend.enums import RunKind
from tests.agent.stubs import Responder, Screener, declines, reply
from tests.backend.builders import add_run

QUICK = RetryPolicy(
    max_attempts=3, initial_interval=0.01, jitter=False, retry_on=TRANSIENT
)


def worker_of(app, respond, store, pause=0.0) -> Worker:
    models = Models(Responder(respond=respond, pause=pause), Screener())
    harness = Harness(app, Persistence(InMemorySaver(), store), models)
    return Worker(app, harness, poll_seconds=0.01, retry=QUICK)


def a_run(seeded, claim_ids, kind=RunKind.DISPATCH, **values) -> dict:
    with seeded.begin() as db:
        run_id = add_run(db, kind, claim_ids=tuple(claim_ids), **values)
    return {
        "run_id": run_id,
        "kind": kind.value,
        "claim_ids": list(claim_ids),
        "claim_agents": 2,
    }


def run_status(seeded, run_id: int) -> str:
    with seeded.connect() as db:
        return db.execute(
            select(runs.c.status).where(runs.c.run_id == run_id)
        ).scalar_one()


def attempt_states(seeded, claim_id: str) -> list[str]:
    query = (
        select(attempts.c.state)
        .where(attempts.c.claim_id == claim_id)
        .order_by(attempts.c.number)
    )
    with seeded.connect() as db:
        return list(db.execute(query).scalars())


def oldest(seeded, count: int) -> list[str]:
    from backend.places import queue  # noqa: PLC0415

    with seeded.connect() as db:
        return [row.claim_id for row in db.execute(queue()).fetchmany(count)]


def test_a_dispatch_works_its_claims_and_finishes(app, seeded, store):
    claims = oldest(seeded, 2)
    run = a_run(seeded, claims)
    reports = worker_of(app, declines, store).work(run)
    assert sorted(reports) == sorted(f"{c}  decline  $0.00" for c in claims)
    assert run_status(seeded, run["run_id"]) == "finished"
    assert [attempt_states(seeded, c) for c in claims] == [["decided"]] * 2


def test_the_worker_takes_a_requested_evaluation_and_scores_it(
    app, signed_in, seeded, copy_of, store
):
    assert app.next_run("direct") is None
    started = signed_in.post(
        "/api/evaluations", json={"labeled_set": "B", "tiny": True, "claim_agents": 5}
    )
    assert started.status_code == 202, started.text
    worker = worker_of(app, declines, store)
    taken = worker.poll()
    assert taken is not None
    assert taken["kind"] == "evaluation"
    assert len(taken["claim_ids"]) == 10
    with seeded.connect() as db:
        row = (
            db.execute(select(runs).where(runs.c.run_id == taken["run_id"]))
            .mappings()
            .one()
        )
    assert row["status"] == "finished"
    assert row["route"] == "direct"
    assert row["measures"] is not None


def test_a_poll_with_no_run_takes_nothing(app, store):
    assert worker_of(app, declines, store).poll() is None


def test_a_rate_limit_waits_and_carries_on_as_the_same_attempt(app, seeded, store):
    (claim,) = oldest(seeded, 1)
    limited = []

    def respond(claim_id, done):
        if done == 0 and not limited:
            limited.append(claim_id)
            return ModelRateLimitError("slow down")
        return declines(claim_id, done)

    worker_of(app, respond, store).work(a_run(seeded, [claim]))
    assert limited
    assert attempt_states(seeded, claim) == ["decided"]


def test_a_claim_still_rate_limited_after_its_waits_stays_in_progress(
    app, seeded, store
):
    (claim,) = oldest(seeded, 1)
    run = a_run(seeded, [claim])
    reports = worker_of(app, lambda c, d: ModelRateLimitError("slow down"), store).work(
        run
    )
    assert "left for the next dispatch" in reports[0]
    assert attempt_states(seeded, claim) == ["unclosed"]
    assert run_status(seeded, run["run_id"]) == "finished"


def test_a_failure_is_retried_once_then_left_for_a_handler_without_stopping_the_run(
    app, seeded, store
):
    bad, good = oldest(seeded, 2)

    def respond(claim_id, done):
        return reply() if claim_id == bad else declines(claim_id, done)

    reports = worker_of(app, respond, store).work(a_run(seeded, [bad, good]))
    assert attempt_states(seeded, bad) == ["failed", "failed"]
    assert attempt_states(seeded, good) == ["decided"]
    assert any(r.startswith(f"{bad}  failed") for r in reports)
    assert any(r.startswith(f"{good}  decline") for r in reports)


def test_a_failure_that_passes_on_the_second_try_is_decided(app, seeded, store):
    (claim,) = oldest(seeded, 1)
    tried = []

    def respond(claim_id, done):
        if not tried:
            tried.append(1)
            return reply()
        return declines(claim_id, done)

    worker_of(app, respond, store).work(a_run(seeded, [claim]))
    assert attempt_states(seeded, claim) == ["failed", "decided"]


def test_a_named_claim_is_worked_with_no_run(app, seeded, store):
    (claim,) = oldest(seeded, 1)
    outcome = worker_of(app, declines, store).harness.work(claim, None, False)
    assert outcome.line == f"{claim}  decline  $0.00"
    assert attempt_states(seeded, claim) == ["decided"]
    with seeded.connect() as db:
        assert db.execute(select(attempts.c.run_id)).scalar_one() is None


def test_the_heartbeat_polls_while_a_run_is_worked(app, seeded, monkeypatch, store):
    (claim,) = oldest(seeded, 1)
    polls = []
    real = app.next_run
    monkeypatch.setattr(
        app, "next_run", lambda route: polls.append(route) or real(route)
    )
    worker_of(app, declines, store, pause=0.05).work(a_run(seeded, [claim]))
    assert polls
    assert set(polls) == {"direct"}


def test_serve_stops_running_runs_first_and_polls_until_told_to_stop(
    app, seeded, store
):
    running = a_run(seeded, [])
    worker = worker_of(app, declines, store)
    original = app.next_run
    app.next_run = lambda route: worker.stopping.set() or original(route)
    worker.serve()
    assert run_status(seeded, running["run_id"]) == "stopped"


def test_ctrl_c_marks_the_run_stopped_and_exits(app, seeded, store):
    running = a_run(seeded, [])
    worker = worker_of(app, declines, store)
    left = []
    previous = signal.getsignal(signal.SIGINT), signal.getsignal(signal.SIGTERM)
    worker.stop_on_signals(left.append)
    try:
        signal.raise_signal(signal.SIGINT)
        signal.raise_signal(signal.SIGTERM)
    finally:
        signal.signal(signal.SIGINT, previous[0])
        signal.signal(signal.SIGTERM, previous[1])
    assert left == [130, 143]
    assert run_status(seeded, running["run_id"]) == "stopped"
    assert worker.stopping.is_set()


def test_a_stopped_runs_claim_is_resumed_by_the_next_dispatch(app, seeded, store):
    (claim,) = oldest(seeded, 1)
    worker = worker_of(app, lambda c, d: ModelRateLimitError("x"), store)
    first = a_run(seeded, [claim])
    worker.work(first)
    with seeded.begin() as db:
        db.execute(
            runs.update()
            .where(runs.c.run_id == first["run_id"])
            .values(status="stopped")
        )
    unclosed = attempt_states(seeded, claim)
    assert unclosed == ["unclosed"]
    second = a_run(seeded, [claim])
    worker_of(app, declines, store).work(second)
    assert attempt_states(seeded, claim) == ["decided"]
    with seeded.connect() as db:
        count = db.execute(
            select(func.count()).where(attempts.c.claim_id == claim)
        ).scalar_one()
    assert count == 1


def test_work_run_with_no_claims_still_finishes(app, seeded):
    run = a_run(seeded, [])
    assert work_run(run, lambda *a: Outcome(""), app, QUICK) == []
    assert run_status(seeded, run["run_id"]) == "finished"


def test_the_worker_can_be_stopped_from_another_thread(app, store):
    worker = worker_of(app, declines, store)
    thread = threading.Thread(target=worker.serve)
    thread.start()
    worker.stopping.set()
    thread.join(timeout=5)
    assert not thread.is_alive()


@pytest.mark.parametrize("flags", [[], ["--confirm", "local", "--agent"]])
def test_reset_takes_one_of_confirm_or_agent(flags):
    from insureco.cli import main  # noqa: PLC0415

    with pytest.raises(SystemExit):
        main(["reset", *flags])


def test_reset_agent_removes_the_local_files_and_nothing_else(tmp_path, monkeypatch):
    from agent import persistence  # noqa: PLC0415
    from insureco.cli import main  # noqa: PLC0415

    checkpoints, memory_file = tmp_path / "c.db", tmp_path / "m.db"
    for file in (checkpoints, memory_file):
        file.write_text("x")
    monkeypatch.delenv("AGENT_DATABASE_URL", raising=False)
    monkeypatch.setattr(persistence, "CHECKPOINT_FILE", checkpoints)
    monkeypatch.setattr(persistence, "MEMORY_FILE", memory_file)
    main(["reset", "--agent"])
    assert not checkpoints.exists()
    assert not memory_file.exists()


def test_claim_agents_work_side_by_side_and_each_claim_is_decided_once(
    app, seeded, store
):
    claims = oldest(seeded, 3)
    together = threading.Barrier(3, timeout=10)

    def respond(claim_id, done):
        if done == 0:
            together.wait()
        return declines(claim_id, done)

    run = a_run(seeded, claims) | {"claim_agents": 3}
    worker_of(app, respond, store).work(run)
    assert [attempt_states(seeded, c) for c in claims] == [["decided"]] * 3


def test_a_claim_that_fails_then_hits_a_rate_limit_still_fails_only_twice(
    app, seeded, store
):
    (claim,) = oldest(seeded, 1)
    seen = []

    def respond(claim_id, done):
        seen.append(done)
        if len(seen) == 1:
            return reply()
        if len(seen) == 2:
            return ModelRateLimitError("slow down")
        return reply()

    worker_of(app, respond, store).work(a_run(seeded, [claim]))
    assert attempt_states(seeded, claim) == ["failed", "failed"]
