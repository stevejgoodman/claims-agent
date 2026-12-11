"""The app on AWS Lambda, behind its Function URL.

The first request a copy of the app gets reads its secrets into the environment
variables the app reads locally. From then on, Mangum hands each request to the app.
"""

import os
from functools import cache
from typing import Any

from mangum import Mangum

from backend.agent_key import KEYS
from backend.database import DATABASE_URL
from backend.main import app
from insureco.connect import with_ca_bundle
from insureco.names import APP, ENV_VARIABLE, agent_key_secret, database_secret
from insureco.secret_store import Secrets, SecretsManager


def read(secrets: Secrets, name: str) -> str:
    """A secret's value, refusing an empty secret by name."""
    value = secrets.read(name)
    if not value:
        raise RuntimeError(f"The secret {name} is empty.")
    return value


def load_secrets(secrets: Secrets, env_name: str) -> None:
    """Set the app's database URL, with this copy's CA bundle, and both agent keys."""
    database = read(secrets, database_secret(env_name, APP))
    os.environ[DATABASE_URL] = with_ca_bundle(database)
    for route, variable in KEYS.items():
        os.environ[variable] = read(secrets, agent_key_secret(env_name, route))


@cache
def adapter() -> Mangum:
    """The app behind Mangum, made once, after the secrets are loaded."""
    load_secrets(SecretsManager(), os.environ[ENV_VARIABLE])
    return Mangum(app, lifespan="off")


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda's entry point."""
    return adapter()(event, context)
