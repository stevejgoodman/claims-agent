"""The app on Lambda: its secrets loaded once, and requests through Mangum."""

import os
import subprocess
import sys

import pytest
from psycopg.conninfo import conninfo_to_dict

from backend import lambda_handler
from backend.main import make_app
from insureco.connect import CA_BUNDLE
from insureco.secret_store import EmptySecret

APP_URL = (
    "postgresql://insureco_app:pw@db.example.com:5432/insureco"
    "?sslmode=verify-full&sslrootcert=/elsewhere/global-bundle.pem"
)
HOST = "abc123.lambda-url.us-east-1.on.aws"


class CountingSecrets:
    def __init__(self, values: dict[str, str | None]) -> None:
        self.values = values
        self.reads: list[str] = []

    def read(self, name: str) -> str | None:
        self.reads.append(name)
        return self.values[name]


def deployed_secrets() -> dict[str, str | None]:
    return {
        "insureco-dev/database/insureco_app": APP_URL,
        "insureco-dev/agent-key/direct": "the-direct-key",
        "insureco-dev/agent-key/gateway": "the-gateway-key",
    }


@pytest.fixture
def on_lambda(on_seeded, monkeypatch):
    """The handler's environment, restored after each test, with a fresh adapter."""
    monkeypatch.setenv("INSURECO_ENV", "dev")
    for variable in ("DATABASE_URL", "AGENT_DIRECT_KEY", "AGENT_GATEWAY_KEY"):
        monkeypatch.delenv(variable, raising=False)
    lambda_handler.adapter.cache_clear()
    yield
    lambda_handler.adapter.cache_clear()


def function_url_event(path: str) -> dict:
    """A request as a Function URL sends it (payload format 2.0)."""
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": HOST, "x-forwarded-proto": "https"},
        "requestContext": {
            "domainName": HOST,
            "http": {
                "method": "GET",
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.7",
                "userAgent": "test",
            },
            "requestId": "request-1",
            "routeKey": "$default",
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }


def test_it_reads_the_secrets_once_and_answers_through_mangum(on_lambda, monkeypatch):
    secrets = CountingSecrets(deployed_secrets())
    monkeypatch.setattr(lambda_handler, "SecretsManager", lambda: secrets)

    first = lambda_handler.handler(function_url_event("/api/health"), None)
    second = lambda_handler.handler(function_url_event("/api/health"), None)

    assert first["statusCode"] == second["statusCode"] == 200
    assert first["body"] == '{"ok":true}'
    assert sorted(secrets.reads) == sorted(deployed_secrets())


def test_the_database_url_uses_the_bundle_beside_the_code(on_lambda, monkeypatch):
    monkeypatch.setattr(
        lambda_handler, "SecretsManager", lambda: CountingSecrets(deployed_secrets())
    )

    lambda_handler.adapter()

    parts = conninfo_to_dict(os.environ["DATABASE_URL"])
    assert parts["sslrootcert"] == str(CA_BUNDLE)
    assert parts["sslmode"] == "verify-full"
    assert os.environ["AGENT_DIRECT_KEY"] == "the-direct-key"
    assert os.environ["AGENT_GATEWAY_KEY"] == "the-gateway-key"


def test_fastapis_docs_are_off_behind_the_function_url(
    on_lambda, monkeypatch, tmp_path
):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "insureco-dev-app")
    # With no pages built, so an unknown path is a 404 rather than the pages.
    monkeypatch.setattr(lambda_handler, "app", make_app(tmp_path))
    monkeypatch.setattr(
        lambda_handler, "SecretsManager", lambda: CountingSecrets(deployed_secrets())
    )

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert (
            lambda_handler.handler(function_url_event(path), None)["statusCode"] == 404
        ), path


def test_an_empty_secret_is_refused_by_name(on_lambda, monkeypatch):
    values = deployed_secrets() | {"insureco-dev/agent-key/gateway": None}
    monkeypatch.setattr(
        lambda_handler, "SecretsManager", lambda: CountingSecrets(values)
    )

    with pytest.raises(EmptySecret, match="insureco-dev/agent-key/gateway is empty"):
        lambda_handler.adapter()


BLOCKED = ("agent", "context_layer", "memory_store", "evals.metrics", "deepeval")
IMPORT_WITH_ONLY_THE_ZIPS_PACKAGES = f"""
import sys

class Refuse:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in {BLOCKED!r} or name in {BLOCKED!r}:
            raise ImportError(f"{{name}} isn't in the app's zip")

sys.meta_path.insert(0, Refuse())
import backend.lambda_handler
"""


def test_the_handler_imports_nothing_the_zip_leaves_out():
    """The zip holds backend, insureco and evals.scoring; nothing else of ours."""
    imported = subprocess.run(  # noqa: S603
        [sys.executable, "-c", IMPORT_WITH_ONLY_THE_ZIPS_PACKAGES],
        capture_output=True,
        text=True,
        check=False,
    )

    assert imported.returncode == 0, imported.stderr
