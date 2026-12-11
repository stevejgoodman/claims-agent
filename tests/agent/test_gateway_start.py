"""Choosing the route at start: the Gateway when GATEWAY_URL is set, checked first
and never falling back to direct, or direct without it; and the route sent on each
`runs/next`."""

import logging

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from agent import settings
from agent.gateway import GatewayRoute
from agent.harness import Harness, Models
from agent.persistence import Persistence
from agent.routes import Direct
from agent.worker import NO_AGENT_DATABASE, Worker, choose_route
from tests.agent.stand_in_gateway import URL, StandInCognito, StandInGateway
from tests.agent.stubs import Screener, Script

COGNITO = (
    settings.COGNITO_TOKEN_URL,
    settings.COGNITO_CLIENT_ID,
    settings.COGNITO_CLIENT_SECRET,
)


@pytest.fixture
def gateway(client, store) -> StandInGateway:
    return StandInGateway(client, store)


@pytest.fixture
def cognito() -> StandInCognito:
    return StandInCognito()


@pytest.fixture
def kept(store) -> Persistence:
    return Persistence(InMemorySaver(), store)


@pytest.fixture
def on_the_gateway(monkeypatch) -> None:
    monkeypatch.setenv(settings.GATEWAY_URL, URL)
    monkeypatch.setenv(settings.DATABASE_URL, "postgresql://agent@aurora/insureco")


@pytest.fixture
def start(app, kept, gateway, cognito):
    """Choose the route as the worker does, with the stand-ins."""
    return lambda: choose_route(
        app,
        kept,
        cognito=cognito.cognito(),
        client_factory=gateway.client_factory(),
    )


def test_without_gateway_url_the_route_is_direct(app, kept, monkeypatch):
    monkeypatch.delenv(settings.GATEWAY_URL, raising=False)
    assert isinstance(choose_route(app, kept), Direct)


@pytest.mark.usefixtures("on_the_gateway")
def test_with_gateway_url_the_route_is_the_gateway_checked_at_start(
    start, gateway, cognito
):
    route = start()

    assert isinstance(route, GatewayRoute)
    assert cognito.metadata == [{}]
    methods = [r["message"].get("method") for r in gateway.requests]
    assert "tools/list" in methods
    assert all(
        r["headers"]["authorization"] == "Bearer token-1" for r in gateway.requests
    )


@pytest.mark.usefixtures("on_the_gateway")
def test_a_missing_tool_stops_the_worker(start, gateway):
    gateway.tools.discard("memory___search_memory")

    with pytest.raises(SystemExit, match="memory___search_memory"):
        start()


@pytest.mark.usefixtures("on_the_gateway")
def test_a_gateway_that_cannot_list_its_tools_stops_the_worker(start, gateway):
    gateway.drop = True

    with pytest.raises(SystemExit, match="Server disconnected"):
        start()


@pytest.mark.usefixtures("on_the_gateway")
def test_no_token_stops_the_worker(start, cognito):
    cognito.refuse = True

    with pytest.raises(SystemExit, match="Cognito refused a token"):
        start()


@pytest.mark.usefixtures("on_the_gateway")
def test_a_missing_cognito_setting_stops_the_worker(app, kept, monkeypatch):
    for name in COGNITO:
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(SystemExit, match="COGNITO_TOKEN_URL isn't set"):
        choose_route(app, kept)


@pytest.mark.usefixtures("on_the_gateway")
def test_the_gateway_without_agent_database_url_warns(start, monkeypatch, caplog):
    monkeypatch.delenv(settings.DATABASE_URL)
    with caplog.at_level(logging.WARNING):
        start()

    assert NO_AGENT_DATABASE in caplog.text


@pytest.mark.usefixtures("on_the_gateway")
def test_the_gateway_with_agent_database_url_does_not_warn(start, caplog):
    with caplog.at_level(logging.WARNING):
        start()

    assert NO_AGENT_DATABASE not in caplog.text


@pytest.mark.parametrize("on_gateway", [False, True])
def test_the_worker_sends_its_route_on_each_poll(
    app, kept, start, monkeypatch, on_gateway
):
    if on_gateway:
        monkeypatch.setenv(settings.GATEWAY_URL, URL)
    else:
        monkeypatch.delenv(settings.GATEWAY_URL, raising=False)
    route = start()
    models = Models(Script(steps=[]), Screener())
    worker = Worker(app, Harness(app, kept, models, route))
    sent = []
    monkeypatch.setattr(app, "next_run", sent.append)

    worker.poll()

    assert sent == ["gateway" if on_gateway else "direct"]
