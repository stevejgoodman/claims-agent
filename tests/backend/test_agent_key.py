"""The agent key guarding every `/agent` route."""

import logging

import pytest
from fastapi.routing import APIRoute, iter_route_contexts

from backend.main import app
from tests.backend.builders import start_body

AGENT_ROUTES = [
    context.route
    for context in iter_route_contexts(app.routes)
    if isinstance(context.route, APIRoute) and context.route.path.startswith("/agent/")
]


@pytest.mark.parametrize("route", ["direct", "gateway"])
def test_both_keys_are_accepted_and_logged(client, queued, agent_keys, route, caplog):
    caplog.set_level(logging.INFO, logger="backend.agent_key")
    response = client.post(
        f"/agent/claims/{queued}/start",
        json=start_body(),
        headers={"X-API-Key": agent_keys[route]},
    )
    assert response.status_code == 200
    assert f"with the {route} key" in caplog.text


def test_no_key_gets_a_401(client, queued):
    del client.headers["X-API-Key"]
    response = client.get(f"/agent/claims/{queued}")
    assert response.status_code == 401
    assert response.json()["detail"] == "This needs the agent's API key."


@pytest.mark.parametrize("key", ["", "wrong"])
def test_a_wrong_key_gets_a_401(client, queued, key):
    response = client.get(f"/agent/claims/{queued}", headers={"X-API-Key": key})
    assert response.status_code == 401


def test_an_unset_key_matches_nothing(client, queued, monkeypatch):
    monkeypatch.setenv("AGENT_GATEWAY_KEY", "")
    response = client.get(f"/agent/claims/{queued}", headers={"X-API-Key": ""})
    assert response.status_code == 401


def test_the_log_names_the_request(client, queued, caplog):
    caplog.set_level(logging.INFO, logger="backend.agent_key")
    client.get(f"/agent/claims/{queued}")
    assert f"GET /agent/claims/{queued} with the direct key" in caplog.text


def test_every_agent_route_needs_the_key(client):
    assert AGENT_ROUTES
    for route in AGENT_ROUTES:
        (method,) = route.methods or {"GET"}
        path = route.path.replace("{claim_id}", "CLM-1001")
        response = client.request(method, path, headers={"X-API-Key": "wrong"})
        assert response.status_code == 401, route.path
