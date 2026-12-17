"""The agent worker's routes, and starting a claim inside and outside a run."""

from datetime import timedelta

import pytest
from sqlalchemy import Connection, insert, literal, select, update

from backend.database import now, run_claims, runs, worker
from backend.enums import AttemptState, Route, RunKind, RunStatus
from backend.gateway_openapi import gateway_openapi
from backend.main import app
from insureco.app_operations import OPERATIONS
from tests.backend.builders import add_attempt, add_run, start_body


def stored_run(seeded, run_id: int) -> dict:
    with seeded.connect() as db:
        query = select(runs).where(runs.c.run_id == run_id)
        return dict(db.execute(query).mappings().one())


def poll(client, route: str = "direct"):
    return client.post("/agent/runs/next", json={"route": route})


# --- runs/next ---


def test_with_no_run_waiting_a_poll_gets_a_204_and_the_worker_is_seen(client, seeded):
    response = poll(client, "gateway")
    assert response.status_code == 204
    assert response.content == b""
    with seeded.connect() as db:
        seen = db.execute(select(worker)).mappings().one()
    assert seen["route"] == Route.GATEWAY
    assert now() - seen["last_seen_at"] < timedelta(seconds=5)


def test_a_poll_takes_the_requested_run(client, seeded, queued):
    claim_ids = (queued, "CLM-1003", "CLM-1002")
    with seeded.begin() as db:
        run_id = add_run(db, RunKind.EVALUATION, RunStatus.REQUESTED, claim_agents=3)
        # Inserted out of order, so only the positions give the order
        db.execute(
            insert(run_claims),
            [
                {
                    "run_id": run_id,
                    "position": position,
                    "claim_id": claim_ids[position],
                }
                for position in (2, 0, 1)
            ],
        )
    response = poll(client)
    assert response.status_code == 200
    assert response.json() == {
        "run_id": run_id,
        "kind": "evaluation",
        "claim_ids": list(claim_ids),
        "claim_agents": 3,
    }
    row = stored_run(seeded, run_id)
    assert row["status"] == RunStatus.RUNNING
    assert row["route"] == Route.DIRECT
    assert row["started_at"] is not None
    assert poll(client).status_code == 204


def test_a_poll_that_loses_the_race_for_a_run_gets_a_204(client, seeded, monkeypatch):
    # Another poll takes the run between this one finding it and taking it
    with seeded.begin() as db:
        run_id = add_run(db, status=RunStatus.RUNNING)
    real_execute = Connection.execute

    def finding_the_taken_run(self, statement, *args, **kwargs):
        if getattr(statement, "is_select", False) and "ORDER BY runs.run_id" in str(
            statement
        ):
            return real_execute(self, select(literal(run_id)))
        return real_execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(Connection, "execute", finding_the_taken_run)
    assert poll(client).status_code == 204


def test_a_poll_during_a_run_is_its_heartbeat(client, seeded):
    with seeded.begin() as db:
        run_id = add_run(db, heartbeat_at=now() - timedelta(seconds=50))
    assert poll(client).status_code == 204
    assert now() - stored_run(seeded, run_id)["heartbeat_at"] < timedelta(seconds=5)


def test_the_worker_routes_need_the_agent_key(client):
    del client.headers["X-API-Key"]
    assert poll(client).status_code == 401
    assert client.post("/agent/runs/stop").status_code == 401
    assert client.post("/agent/runs/1/finish").status_code == 401


# --- finish and stop ---


def test_finishing_a_running_run(client, seeded):
    with seeded.begin() as db:
        run_id = add_run(db)
    response = client.post(f"/agent/runs/{run_id}/finish")
    assert response.status_code == 200
    assert response.json()["status"] == RunStatus.FINISHED
    assert stored_run(seeded, run_id)["ended_at"] is not None


def test_stop_marks_every_running_run_stopped(client, seeded):
    with seeded.begin() as db:
        running = add_run(db)
        finished = add_run(db, status=RunStatus.FINISHED)
    response = client.post("/agent/runs/stop")
    assert response.json() == [running]
    assert stored_run(seeded, running)["status"] == RunStatus.STOPPED
    assert stored_run(seeded, finished)["status"] == RunStatus.FINISHED
    assert client.post("/agent/runs/stop").json() == []


def test_finishing_a_stopped_run_gets_a_409(client, seeded):
    with seeded.begin() as db:
        run_id = add_run(db, status=RunStatus.STOPPED)
    response = client.post(f"/agent/runs/{run_id}/finish")
    assert response.status_code == 409
    assert response.json()["detail"] == f"Run {run_id} isn't running."


def test_finishing_an_unknown_run_gets_a_404(client):
    assert client.post("/agent/runs/999/finish").status_code == 404


# --- start_claim with a run ---


def test_a_run_opens_the_attempt_as_its_own(client, seeded, queued, start):
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=(queued,))
    attempt = start(queued, run_id=run_id)
    assert attempt["run_id"] == run_id
    assert attempt["number"] == 1


def test_a_claim_outside_the_run_gets_a_409(client, seeded, queued):
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=("CLM-1002",))
    response = client.post(f"/agent/claims/{queued}/start", json=start_body(run_id))
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Claim {queued} isn't one of run {run_id}'s claims."
    )


@pytest.mark.parametrize(
    "status", [RunStatus.REQUESTED, RunStatus.STOPPED, RunStatus.FINISHED]
)
def test_a_run_that_isnt_running_gets_a_409(client, seeded, queued, status):
    with seeded.begin() as db:
        run_id = add_run(db, status=status, claim_ids=(queued,))
    response = client.post(f"/agent/claims/{queued}/start", json=start_body(run_id))
    assert response.status_code == 409
    assert "isn't running" in response.json()["detail"]


def test_an_unknown_run_gets_a_404(client, queued):
    response = client.post(f"/agent/claims/{queued}/start", json=start_body(999))
    assert response.status_code == 404


def test_a_new_dispatch_carries_on_a_stopped_ones_attempt(
    client, seeded, queued, start
):
    with seeded.begin() as db:
        first = add_run(db, claim_ids=(queued,))
    opened = start(queued, run_id=first)
    with seeded.begin() as db:
        db.execute(update(runs).values(status=RunStatus.STOPPED))
        second = add_run(db, claim_ids=(queued,))
    resumed = start(queued, trace_id="trace-2", run_id=second)
    assert resumed["attempt_id"] == opened["attempt_id"]
    assert resumed["number"] == 1
    assert resumed["run_id"] == second
    assert resumed["trace_id"] == "trace-2"


STEP = {
    "step_id": "s1",
    "kind": "tool_call",
    "line": "Read the claim",
    "sources": [],
    "result": None,
    "error": None,
}


@pytest.mark.parametrize(
    "call",
    [
        ("steps", STEP),
        ("model-calls", {"input_tokens": 1, "output_tokens": 1, "cost": 0.01}),
        ("fail", {"error": "Timed out."}),
        (
            "decision",
            {
                "decision": "refer",
                "payout": 0.0,
                "section": "s",
                "reason": "r",
                "decided_by": "d",
            },
        ),
    ],
)
def test_a_stopped_runs_claim_agent_cant_carry_on(client, seeded, queued, start, call):
    path, body = call
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=(queued,))
    start(queued, run_id=run_id)
    assert client.post("/agent/runs/stop").json() == [run_id]
    response = client.post(f"/agent/claims/{queued}/{path}", json=body)
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Run {run_id} isn't running, so it can't work claim {queued}."
    )


# --- One named claim, with no run ---


def test_a_named_claim_inside_an_active_run_gets_a_409(client, seeded, queued):
    with seeded.begin() as db:
        run_id = add_run(db, claim_ids=(queued,))
        add_attempt(db, queued, 1, AttemptState.UNCLOSED, run_id=run_id)
    response = client.post(f"/agent/claims/{queued}/start", json=start_body())
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Claim {queued} is being worked by run {run_id}."
    )


def test_a_named_claim_carries_on_a_stopped_runs_attempt(client, seeded, queued):
    with seeded.begin() as db:
        run_id = add_run(db, status=RunStatus.STOPPED, claim_ids=(queued,))
        add_attempt(db, queued, 1, AttemptState.UNCLOSED, run_id=run_id)
    response = client.post(f"/agent/claims/{queued}/start", json=start_body())
    assert response.status_code == 200
    assert response.json()["run_id"] is None


def test_a_named_claim_with_no_attempt_in_the_run_can_start(
    client, seeded, queued, start
):
    with seeded.begin() as db:
        add_run(db, claim_ids=(queued,))
    assert start(queued)["run_id"] is None


def test_a_copy_cant_be_worked_as_a_named_claim(client, set_b_claim, copy_of):
    copy_id = copy_of(set_b_claim)
    response = client.post(f"/agent/claims/{copy_id}/start", json=start_body())
    assert response.status_code == 409
    assert response.json()["detail"] == (
        f"Claim {copy_id} is an evaluation copy, so only its evaluation can work it."
    )


# --- The Gateway's file ---


def test_the_gateway_file_leaves_out_the_worker_routes():
    document = gateway_openapi(app, "https://app.example.com")
    operations = {
        operation["operationId"]
        for path in document["paths"].values()
        for operation in path.values()
    }
    assert operations == set(OPERATIONS)
    assert not any(path.startswith("/agent/runs") for path in document["paths"])
