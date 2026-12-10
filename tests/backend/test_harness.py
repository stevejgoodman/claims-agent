"""The harness-only operations: failing an attempt, model calls and steps."""

import pytest
from sqlalchemy import insert, select

from backend.database import attempts, now, steps
from backend.enums import AttemptState, Place
from backend.places import place_of

CLAIM = "CLM-1001"
LOOKUP_SOURCE = {
    "file": "claims_manual.md",
    "system": "Claims operations",
    "owner": "Head of claims operations",
    "reviewed": "2026-09-01",
}


def step(step_id: str, kind: str = "tool_call", **overrides) -> dict:
    return {
        "step_id": step_id,
        "kind": kind,
        "line": "Read the claim",
        "sources": [],
        "result": "ok",
        "error": None,
        **overrides,
    }


def post_step(client, body: dict, claim_id: str = CLAIM):
    return client.post(f"/agent/claims/{claim_id}/steps", json=body)


def fail(client, error: str = "The model's answer couldn't be parsed."):
    return client.post(f"/agent/claims/{CLAIM}/fail", json={"error": error})


def place(seeded) -> Place:
    with seeded.connect() as db:
        return place_of(db, CLAIM)


# --- fail_claim ---


def test_failing_closes_the_attempt_with_its_error(client, seeded, start):
    start(CLAIM)
    attempt = fail(client).json()
    assert attempt["state"] == AttemptState.FAILED
    assert attempt["error"] == "The model's answer couldn't be parsed."
    assert attempt["ended_at"]
    assert place(seeded) == Place.IN_PROGRESS


def test_two_failures_leave_the_claim_for_a_handler(client, seeded, start):
    start(CLAIM)
    fail(client)
    assert start(CLAIM)["number"] == 2
    fail(client)
    assert place(seeded) == Place.LEFT_FOR_HANDLER


def test_failing_with_no_open_attempt_is_a_409(client):
    assert fail(client).status_code == 409


# --- record_model_call ---


def test_model_calls_add_up_on_the_attempt(client, start):
    start(CLAIM)
    for tokens, cost in ((1000, 0.002), (500, 0.0015)):
        client.post(
            f"/agent/claims/{CLAIM}/model-calls",
            json={"input_tokens": tokens, "output_tokens": tokens // 10, "cost": cost},
        )
    attempt = start(CLAIM)
    assert attempt["input_tokens"] == 1500
    assert attempt["output_tokens"] == 150
    assert attempt["cost"] == pytest.approx(0.0035)


def test_a_model_call_needs_an_open_attempt(client):
    response = client.post(
        f"/agent/claims/{CLAIM}/model-calls",
        json={"input_tokens": 1, "output_tokens": 1, "cost": 0},
    )
    assert response.status_code == 409


# --- record_step ---


def test_steps_are_numbered_in_order(client, start):
    attempt = start(CLAIM)
    first = post_step(client, step("ckpt-1:0")).json()
    lookup = step("ckpt-1:1", "lookup", sources=[LOOKUP_SOURCE], result=None)
    second = post_step(client, lookup).json()
    assert (first["number"], second["number"]) == (1, 2)
    assert second["attempt_id"] == attempt["attempt_id"]
    assert second["sources"] == [LOOKUP_SOURCE]


def test_a_repeated_step_id_is_ignored(client, start):
    start(CLAIM)
    post_step(client, step("ckpt-1:0", line="First"))
    again = post_step(client, step("ckpt-1:0", line="Again")).json()
    assert again["line"] == "First"
    following = post_step(client, step("ckpt-1:1")).json()
    assert following["number"] == 2


def test_a_security_check_step_sets_the_attempts_result(client, seeded, start):
    start(CLAIM)
    check = step("ckpt-0:0", "security_check", line="No instruction to the handler")
    post_step(client, check)
    query = select(attempts.c.security_check).where(attempts.c.claim_id == CLAIM)
    with seeded.connect() as db:
        assert db.execute(query).scalar_one() == "No instruction to the handler"


def test_a_step_with_no_attempt_is_a_409(client):
    response = post_step(client, step("ckpt-1:0"))
    assert response.status_code == 409
    assert (
        response.json()["detail"]
        == f"Claim {CLAIM} has no open or decided attempt to record a step on."
    )


def test_steps_are_taken_after_a_decision_closes_the_attempt(client, start):
    start(CLAIM)
    client.post(
        f"/agent/claims/{CLAIM}/decision",
        json={
            "decision": "decline",
            "payout": 0,
            "section": "Policy wording, section 5",
            "reason": "Unattended belongings aren't covered.",
            "decided_by": "claim-agent@test",
        },
    )
    saved = post_step(client, step("ckpt-2:0", "memory_save", line="Saved the claim"))
    assert saved.status_code == 200


def test_steps_are_refused_after_the_attempt_failed(client, start):
    start(CLAIM)
    post_step(client, step("ckpt-1:0", "attempt_failed", line="Gave up"))
    fail(client)
    assert post_step(client, step("ckpt-1:1")).status_code == 409


def test_a_step_needs_every_field(client, start):
    start(CLAIM)
    body = step("ckpt-1:0")
    del body["error"]
    body["kind"] = "nap"
    response = post_step(client, body)
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail.startswith("kind: Input should be 'security_check'")
    assert detail.endswith("error is required.")


def test_a_step_takes_the_number_after_one_recorded_first(client, seeded, start):
    attempt = start(CLAIM)
    with seeded.begin() as db:
        db.execute(
            insert(steps).values(
                step_id="other-worker:0",
                attempt_id=attempt["attempt_id"],
                number=1,
                recorded_at=now(),
                kind="tool_call",
                line="Recorded first",
                sources=[],
            )
        )
    assert post_step(client, step("ckpt-1:0")).json()["number"] == 2


def test_a_step_id_from_another_claim_is_refused(client, start):
    start(CLAIM)
    post_step(client, step("shared-id"))
    start("CLM-1002")
    response = post_step(client, step("shared-id"), claim_id="CLM-1002")
    assert response.status_code == 409
