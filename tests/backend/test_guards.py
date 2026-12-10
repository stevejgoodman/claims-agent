"""The two guards: the agent key on `/agent`, a session on `/api`, never both, and
the Origin check on handler actions."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient

from backend.agent_key import the_agent
from backend.handler_guard import same_origin, signed_in_handler
from backend.main import app, make_app
from tests.backend.conftest import DANA, DIRECT_KEY, PASSWORD

OPEN_ROUTES = {"/api/health", "/api/sign-in", "/api/sign-out"}
FASTAPI_OWN = {"/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json"}
# The handler pages' build is public by design (ADR 0008): its files and its catch-all
PAGES = {"/assets", "/{path:path}"}
NO_PAGES = Path("no-dashboard-build")


def calls(dependant: Dependant) -> set:
    """Every function a route depends on, however deep."""
    found = {dependant.call}
    for inner in dependant.dependencies:
        found |= calls(inner)
    return found


def guard_breaks(application: FastAPI) -> list[str]:
    """Every route that sits outside the two guards and the open list."""
    breaks = []
    for route in (context.route for context in iter_route_contexts(application.routes)):
        if isinstance(route, APIRoute):
            guards = calls(route.dependant) & {the_agent, signed_in_handler}
            if len(guards) == 2:
                breaks.append(f"{route.path} takes both guards")
            elif route.path in PAGES:
                continue
            elif not guards and route.path not in OPEN_ROUTES:
                breaks.append(f"{route.path} has no guard")
            if route.path.startswith("/api/") and same_origin not in calls(
                route.dependant
            ):
                breaks.append(f"{route.path} has no Origin check")
        elif getattr(route, "path", None) not in FASTAPI_OWN | PAGES:
            breaks.append(f"{getattr(route, 'path', route)} is outside the routers")
    return breaks


def test_every_route_sits_behind_one_guard_or_is_open():
    assert guard_breaks(app) == []


def test_the_walk_catches_a_route_with_no_guard():
    unguarded = make_app(NO_PAGES)

    @unguarded.get("/api/sneaky")
    def sneaky() -> dict:
        return {}

    assert guard_breaks(unguarded) == [
        "/api/sneaky has no guard",
        "/api/sneaky has no Origin check",
    ]


def test_the_walk_catches_a_mounted_app():
    mounted = make_app(NO_PAGES)
    mounted.mount("/files", FastAPI())
    assert guard_breaks(mounted) == ["/files is outside the routers"]


def test_a_handler_route_ignores_the_agent_key(browser):
    response = browser.get("/api/me", headers={"X-API-Key": DIRECT_KEY})
    assert response.status_code == 401


def test_the_docs_are_on_locally(browser):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert browser.get(path).status_code == 200


def test_the_docs_are_off_when_deployed(monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "insureco-dev-app")
    deployed = make_app(NO_PAGES)
    with TestClient(deployed) as remote:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert remote.get(path).status_code == 404
    assert guard_breaks(deployed) == []


def sign_in(browser, origin: str | None):
    headers = {"Origin": origin} if origin else {}
    body = {"email": DANA, "password": PASSWORD}
    browser.headers.pop("Origin", None)
    return browser.post("/api/sign-in", json=body, headers=headers)


def test_an_allowed_origin_goes_through_locally(browser):
    assert sign_in(browser, "http://localhost:5173").status_code == 200


@pytest.mark.parametrize("origin", [None, "https://evil.example"])
def test_a_missing_or_foreign_origin_gets_a_403_locally(browser, origin):
    response = sign_in(browser, origin)
    assert response.status_code == 403
    assert "didn't come from InsureCo's claims pages" in response.json()["detail"]


def test_with_no_app_origins_nothing_is_allowed_locally(browser, monkeypatch):
    monkeypatch.delenv("APP_ORIGINS")
    assert sign_in(browser, "http://localhost:5173").status_code == 403


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("https://localhost", 200),
        ("http://localhost", 403),
        ("http://localhost:5173", 403),
        (None, 403),
    ],
)
def test_deployed_the_origin_must_be_https_and_the_host(
    browser, monkeypatch, origin, status
):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "insureco-dev-app")
    assert sign_in(browser, origin).status_code == status


def test_a_read_needs_no_origin(signed_in):
    signed_in.headers.pop("Origin")
    assert signed_in.get("/api/me").status_code == 200


def test_health_is_open(browser):
    browser.headers.pop("Origin")
    response = browser.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
