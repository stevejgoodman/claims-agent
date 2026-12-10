"""InsureCo's claims app: the system of record."""

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from backend.agent_routes import router as agent_router
from backend.api_routes import open_router
from backend.api_routes import router as api_router
from backend.dashboard import DIST, mount_dashboard
from backend.environment import deployed
from backend.errors import unreadable

logging.basicConfig(level=logging.INFO)


def make_app(dist: Path = DIST) -> FastAPI:
    """Build the app: `/agent` for the agent, `/api` for the handler pages, and
    FastAPI's own docs and full OpenAPI file only when it isn't deployed. The
    handler pages come last, from `dist`, when it has been built."""
    local = not deployed()
    app = FastAPI(
        title="InsureCo claims",
        docs_url="/docs" if local else None,
        redoc_url="/redoc" if local else None,
        openapi_url="/openapi.json" if local else None,
    )
    app.add_exception_handler(RequestValidationError, unreadable)
    app.include_router(agent_router)
    app.include_router(open_router)
    app.include_router(api_router)
    mount_dashboard(app, dist)
    return app


app = make_app()
