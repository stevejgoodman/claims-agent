"""InsureCo's claims app: the system of record."""

import logging

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from backend.agent_routes import router as agent_router
from backend.errors import unreadable

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="InsureCo claims")
app.add_exception_handler(RequestValidationError, unreadable)
app.include_router(agent_router)
