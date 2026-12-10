"""InsureCo's claims app: the system of record."""

import logging

from fastapi import FastAPI

from backend.agent_routes import router as agent_router

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="InsureCo claims")
app.include_router(agent_router)
