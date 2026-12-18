"""What the agent does when the app is throttled or fails on either route, and a
claim worked again after the app's database is dropped and seeded."""

from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import select

from agent import app as app_client
from agent.app import App, AppRateLimited
from agent.gateway import GatewayRoute
from agent.harness import Harness, Models, thread_of
from agent.persistence import Persistence
from agent.steps import Step, StepRecorder
from agent.tokens import AttemptToken
from backend import main
from backend.database import attempts
from backend.seed import reset, seed
from insureco.app_operations import failure_text
from tests.agent.helpers import steps_of
from tests.agent.stand_in_gateway import StandInCognito, StandInGateway
from tests.agent.stubs import Responder, Screener, Script, decline, declines, reply
from tests.agent.test_claim_graph import decision_of, kinds
from tests.agent.test_worker import QUICK, a_run, attempt_states, oldest, worker_of
from tests.backend.conftest import DIRECT_KEY

THROTTLED = '{"Message":"Rate Exceeded."}'
BROKEN = '{"detail":"The app broke."}'
SERVER_ERROR = "Server error: API request failed with status: 500 - {body}"
WAITS = (0, 0, 0, 0)
TRIES = len(WAITS) + 1  # the first try, and one after each wait
FOREVER = TRIES * QUICK.max_attempts


class Throttling(TestClient):
    """The app in-process, answering with a status instead of the app for the first
    `times` requests whose path ends with `path`: a throttle unless told otherwise."""

    def __init__(self, path: str, times: int, status: int = 429) -> None:
        super().__init__(main.app, headers={"X-API-Key": DIRECT_KEY})
        self.path, self.left, self.status = path, times, status
        self.turned_away = 0

    def request(self, method, url, *args, **kwargs):
        if str(url).endswith(self.path) and self.left:
            self.left -= 1
            self.turned_away += 1
            body = THROTTLED if self.status == 429 else BROKEN
            return httpx.Response(self.status, text=body)
        return super().request(method, url, *args, **kwargs)

    def agent_client(self) -> App:
        """The agent's client to the app, through this test client."""
        return App(cast(httpx.Client, self))


@pytest.fixture(autouse=True)
def no_waits(monkeypatch) -> None:
    monkeypatch.setattr(app_client, "THROTTLE_WAITS", WAITS)


@pytest.fixture
def on_the_gateway(app, client, store):
    """A harness on the Gateway route that declines, and its stand-in Gateway."""
    gateway = StandInGateway(client, store)
    tokens = StandInCognito().cognito()
    route = GatewayRoute(
        gateway.server(), tokens, AttemptToken(tokens, {}), "start-up-session"
    )
    kept = Persistence(InMemorySaver(), store)
    models = Models(Script(steps=decline()), Screener())
    return Harness(app, kept, models, route), gateway


def error_of_attempt(seeded, claim_id: str) -> str:
    query = select(attempts.c.error).where(attempts.c.claim_id == claim_id)
    with seeded.connect() as db:
        return db.execute(query).scalars().first()


def carried_on_once(seeded, claim_id: str) -> None:
    """The claim was decided by one attempt that never repeated a step."""
    assert attempt_states(seeded, claim_id) == ["decided"]
    lines = [step["line"] for step in steps_of(seeded, claim_id)]
    assert len(lines) == len(set(lines))
    assert kinds(seeded, claim_id).count("security_check") == 1


# A throttled app, direct


def test_a_throttle_that_passes_is_waited_out_and_the_step_recorded_once(
    client, seeded, queued
):
    throttling = Throttling("/steps", times=TRIES - 1)
    app = throttling.agent_client()
    app.start_claim(queued, "test@abc", "trace", None)
    step = {"step_id": "s1", "kind": "tool_call", "line": "one"}
    app.record_step(queued, {**step, "sources": [], "result": None, "error": None})

    assert throttling.turned_away == TRIES - 1
    assert [step["line"] for step in steps_of(seeded, queued)] == ["one"]


def test_a_step_throttled_past_the_waits_is_logged_and_not_sent_again(
    client, seeded, queued, caplog
):
    throttling = Throttling("/steps", times=TRIES)
    app = throttling.agent_client()
    app.start_claim(queued, "test@abc", "trace", None)
    recorder = StepRecorder(app, queued, f"{queued}/test")
    recorder.record("k1", Step(kind="tool_call", line="one"))

    assert throttling.turned_away == TRIES
    assert steps_of(seeded, queued) == []
    assert "step not recorded" in caplog.text


def test_a_throttle_that_outlasts_the_waits_is_a_rate_limit(client, queued):
    app = Throttling("/start", times=TRIES).agent_client()
    with pytest.raises(AppRateLimited):
        app.start_claim(queued, "test@abc", "trace", None)


def test_a_throttled_claim_carries_on_as_the_same_attempt(client, seeded, store):
    (claim,) = oldest(seeded, 1)
    app = Throttling("/decision", times=TRIES).agent_client()
    worker_of(app, declines, store).work(a_run(seeded, [claim]))

    carried_on_once(seeded, claim)


def test_a_claim_throttled_through_its_retries_stays_in_progress(client, seeded, store):
    (claim,) = oldest(seeded, 1)
    run = a_run(seeded, [claim])
    app = Throttling("/decision", times=FOREVER).agent_client()
    reports = worker_of(app, declines, store).work(run)

    assert "left for the next dispatch" in reports[0]
    assert attempt_states(seeded, claim) == ["unclosed"]


def test_a_throttled_start_is_left_for_the_next_dispatch(client, seeded, store):
    (claim,) = oldest(seeded, 1)
    app = Throttling("/start", times=FOREVER).agent_client()
    reports = worker_of(app, declines, store).work(a_run(seeded, [claim]))

    assert "left for the next dispatch" in reports[0]
    assert attempt_states(seeded, claim) == []


def test_a_throttled_fail_leaves_the_attempt_unclosed_not_closed(client, seeded, store):
    (claim,) = oldest(seeded, 1)
    app = Throttling("/fail", times=FOREVER).agent_client()
    reports = worker_of(app, lambda c, d: reply(), store).work(a_run(seeded, [claim]))

    assert "left for the next dispatch" in reports[0]
    assert attempt_states(seeded, claim) == ["unclosed"]


# A throttled app, through the Gateway


def test_a_throttle_through_the_gateway_that_passes_is_decided_on_one_attempt(
    on_the_gateway, seeded, queued
):
    harness, gateway = on_the_gateway
    name = "app___record_decision"
    gateway.errors[name] = failure_text(429, THROTTLED)
    gateway.error_times[name] = TRIES - 1

    outcome = harness.work(queued, None, evaluation=False)

    assert outcome.line == f"{queued}  decline  $0.00"
    assert gateway.called.count(name) == TRIES
    carried_on_once(seeded, queued)


@pytest.mark.parametrize("name", ["app___get_claim", "app___record_decision"])
def test_a_throttle_through_the_gateway_that_outlasts_the_waits_is_a_rate_limit(
    on_the_gateway, seeded, queued, name
):
    harness, gateway = on_the_gateway
    gateway.errors[name] = failure_text(429, THROTTLED)

    with pytest.raises(AppRateLimited):
        harness.work(queued, None, evaluation=False)
    assert attempt_states(seeded, queued) == ["unclosed"]


# An app 5xx fails the attempt on both routes


def test_an_app_500_fails_the_attempt_direct(client, seeded, store):
    (claim,) = oldest(seeded, 1)
    app = Throttling("/decision", times=1, status=500).agent_client()
    reports = worker_of(app, declines, store).work(a_run(seeded, [claim]))

    assert attempt_states(seeded, claim) == ["failed", "decided"]
    assert error_of_attempt(seeded, claim) == "The app broke."
    assert reports == [f"{claim}  decline  $0.00"]


def test_an_app_500_fails_the_attempt_through_the_gateway(
    on_the_gateway, seeded, queued
):
    harness, gateway = on_the_gateway
    gateway.errors["app___record_decision"] = SERVER_ERROR.format(body=BROKEN)
    outcome = harness.work(queued, None, evaluation=False)

    assert outcome.failed
    assert attempt_states(seeded, queued) == ["failed"]
    assert error_of_attempt(seeded, queued) == SERVER_ERROR.format(body=BROKEN)


# A claim worked again after the app's database is dropped and seeded


def test_a_reseeded_claim_starts_afresh_beside_an_old_checkpoint(
    app, seeded, store, queued
):
    saver = InMemorySaver()
    models = Models(Responder(respond=declines), Screener())
    harness = Harness(app, Persistence(saver, store), models)
    assert harness.work(queued, None, evaluation=False).line.endswith("decline  $0.00")

    reset(seeded)
    seed(seeded)
    outcome = harness.work(queued, None, evaluation=False)

    assert outcome.line == f"{queued}  decline  $0.00"
    assert decision_of(seeded, queued)["decision"] == "decline"


def test_the_thread_names_the_start_in_utc_whatever_its_timezone():
    utc = {
        "claim_id": "CLM-1",
        "attempt_id": 3,
        "started_at": "2026-12-13T13:00:00+00:00",
    }
    paris = {**utc, "started_at": "2026-12-13T14:00:00+01:00"}

    assert thread_of(paris) == thread_of(utc)
    assert thread_of(utc) == "CLM-1/attempt-3-2026-12-13T13:00:00+00:00"
