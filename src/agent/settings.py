"""Every environment variable the agent worker reads, each name written once. The
worker never reads `.env` itself: `make dev` loads it."""

import os

API_URL = "CLAIMS_AGENT_API"
API_KEY = "CLAIMS_AGENT_API_KEY"
DATABASE_URL = "AGENT_DATABASE_URL"
SECURITY_CHECK_MODEL = "SECURITY_CHECK_MODEL"
OPENROUTER_KEY = "OPENROUTER_API_KEY"
GATEWAY_URL = "GATEWAY_URL"
COGNITO_CLIENT_ID = "COGNITO_CLIENT_ID"
COGNITO_CLIENT_SECRET = "COGNITO_CLIENT_SECRET"  # noqa: S105 (a variable's name)
COGNITO_TOKEN_URL = "COGNITO_TOKEN_URL"  # noqa: S105 (a variable's name)
LOCAL_API = "http://localhost:8000"


def api_url() -> str:
    """Where the app is."""
    return os.environ.get(API_URL, LOCAL_API)


def api_key() -> str:
    """The direct agent key, read now so a changed key is used from the next
    request."""
    return os.environ[API_KEY]


def database_url() -> str | None:
    """Aurora as `insureco_agent`, or none for SQLite files in `.local/`."""
    return os.environ.get(DATABASE_URL) or None


def security_check_model(default: str) -> str:
    """The security check's model, or the claim agent's own."""
    return os.environ.get(SECURITY_CHECK_MODEL) or default


def openrouter_key() -> str:
    """The key for the claim agent's and the security check's models."""
    return os.environ[OPENROUTER_KEY]


def gateway_url() -> str | None:
    """The Gateway's MCP URL, or none for the direct route."""
    return os.environ.get(GATEWAY_URL) or None


def required(name: str) -> str:
    """A variable the Gateway route can't start without."""
    value = os.environ.get(name)
    if not value:
        raise LookupError(f"{name} isn't set")
    return value
