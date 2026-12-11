import pytest
from botocore.exceptions import ClientError

from insureco import secret_store
from insureco.secret_store import SecretsManager


def error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, "GetSecretValue")


class FakeClient:
    def __init__(self, value=None, existing=True, failure=None):
        self.value, self.existing, self.failure = value, existing, failure
        self.puts = []

    def get_secret_value(self, SecretId):
        if self.failure:
            raise self.failure
        if self.value is None:
            raise error("ResourceNotFoundException")
        return {"SecretString": self.value}

    def describe_secret(self, SecretId):
        if not self.existing:
            raise error("ResourceNotFoundException")

    def put_secret_value(self, SecretId, SecretString):
        self.puts.append((SecretId, SecretString))


def manager(monkeypatch, client: FakeClient) -> SecretsManager:
    monkeypatch.setattr(secret_store.boto3, "client", lambda _: client)
    return SecretsManager()


def test_reads_a_filled_secret(monkeypatch):
    assert manager(monkeypatch, FakeClient(value="url")).read("n") == "url"


def test_an_existing_secret_with_no_version_is_empty(monkeypatch):
    assert manager(monkeypatch, FakeClient()).read("n") is None


def test_a_missing_secret_is_an_error_not_an_empty_one(monkeypatch):
    with pytest.raises(ClientError):
        manager(monkeypatch, FakeClient(existing=False)).read("n")


def test_other_errors_pass_through(monkeypatch):
    with pytest.raises(ClientError):
        manager(monkeypatch, FakeClient(failure=error("AccessDeniedException"))).read(
            "n"
        )


def test_writes_a_new_version(monkeypatch):
    client = FakeClient()

    manager(monkeypatch, client).write("n", "url")

    assert client.puts == [("n", "url")]
