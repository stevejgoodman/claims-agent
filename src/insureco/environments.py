"""The settings the worker needs to work against a deployed environment, which
`insureco env pull` writes into `.env` and `insureco env clear` removes."""

from agent import settings
from backend.agent_key import KEYS
from insureco.connect import with_ca_bundle
from insureco.deployed import Deployed
from insureco.names import (
    AGENT,
    APP_STACK,
    APP_URL_OUTPUT,
    CLIENT_ID_OUTPUT,
    DIRECT,
    GATEWAY_URL_OUTPUT,
    TOKEN_URL_OUTPUT,
    USER_POOL_OUTPUT,
    agent_key_secret,
    database_secret,
    stack_name,
)
from insureco.secret_store import Secrets, required

PULLED = (
    settings.API_URL,
    settings.API_KEY,
    settings.DATABASE_URL,
    settings.GATEWAY_URL,
    settings.COGNITO_CLIENT_ID,
    settings.COGNITO_CLIENT_SECRET,
    settings.COGNITO_TOKEN_URL,
)
# Locally the worker sends the key the local app accepts as its direct key.
LOCAL_KEY = KEYS[DIRECT]


class NotDeployed(Exception):
    """The environment hasn't been deployed far enough to pull its settings."""


def app_output(env_name: str, deployed: Deployed, name: str) -> str:
    """One of the app stack's outputs, which must be there."""
    stack = stack_name(env_name, APP_STACK)
    value = deployed.output(stack, name)
    if not value:
        raise NotDeployed(f"{stack} has no {name} output: deploy it first.")
    return value


def client_secret(env_name: str, deployed: Deployed, client_id: str) -> str:
    """The agent's Cognito client's secret, read from Cognito."""
    pool_id = app_output(env_name, deployed, USER_POOL_OUTPUT)
    secret = deployed.client_secret(pool_id, client_id)
    if not secret:
        raise NotDeployed(f"Cognito client {client_id} has no secret.")
    return secret


def settings_for(env_name: str, secrets: Secrets, deployed: Deployed) -> dict[str, str]:
    """The app's URL, the direct agent key, Aurora as `insureco_agent` with the CA
    bundle in this checkout, and the Gateway's URL with the agent's Cognito client."""
    api_url = app_output(env_name, deployed, APP_URL_OUTPUT).rstrip("/")
    client_id = app_output(env_name, deployed, CLIENT_ID_OUTPUT)
    return {
        settings.API_URL: api_url,
        settings.API_KEY: required(secrets, agent_key_secret(env_name, DIRECT)),
        settings.DATABASE_URL: with_ca_bundle(
            required(secrets, database_secret(env_name, AGENT))
        ),
        settings.GATEWAY_URL: app_output(env_name, deployed, GATEWAY_URL_OUTPUT),
        settings.COGNITO_CLIENT_ID: client_id,
        settings.COGNITO_CLIENT_SECRET: client_secret(env_name, deployed, client_id),
        settings.COGNITO_TOKEN_URL: app_output(env_name, deployed, TOKEN_URL_OUTPUT),
    }
