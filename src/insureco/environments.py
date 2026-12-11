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
    DIRECT,
    agent_key_secret,
    database_secret,
    stack_name,
)
from insureco.secret_store import Secrets, required

PULLED = (settings.API_URL, settings.API_KEY, settings.DATABASE_URL)
# Locally the worker sends the key the local app accepts as its direct key.
LOCAL_KEY = KEYS[DIRECT]


class NotDeployed(Exception):
    """The environment hasn't been deployed far enough to pull its settings."""


def app_url(env_name: str, deployed: Deployed) -> str:
    """The app's Function URL, with no trailing slash."""
    stack = stack_name(env_name, APP_STACK)
    url = deployed.output(stack, APP_URL_OUTPUT)
    if not url:
        raise NotDeployed(f"{stack} has no {APP_URL_OUTPUT} output: deploy it first.")
    return url.rstrip("/")


def settings_for(env_name: str, secrets: Secrets, deployed: Deployed) -> dict[str, str]:
    """The app's URL, the direct agent key, and Aurora as `insureco_agent` with the
    CA bundle in this checkout."""
    return {
        settings.API_URL: app_url(env_name, deployed),
        settings.API_KEY: required(secrets, agent_key_secret(env_name, DIRECT)),
        settings.DATABASE_URL: with_ca_bundle(
            required(secrets, database_secret(env_name, AGENT))
        ),
    }
