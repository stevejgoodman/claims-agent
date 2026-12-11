"""Secrets Manager: the role URLs `db-init` writes, and the agent keys.

Everything else sees only the `Secrets` protocol, so tests use a fake.
"""

from typing import Protocol

import boto3
from botocore.exceptions import ClientError


class Secrets(Protocol):
    def read(self, name: str) -> str | None:
        """The secret's value, or None when it is empty."""

    def write(self, name: str, value: str) -> None:
        """Store ``value`` as the secret's newest version."""


class EmptySecret(Exception):
    """A secret that should hold a value holds none."""


def required(secrets: Secrets, name: str) -> str:
    """A secret's value, refusing an empty one by name."""
    value = secrets.read(name)
    if not value:
        raise EmptySecret(f"The secret {name} is empty.")
    return value


class SecretsManager:
    """Secrets Manager in the region and account of the current credentials."""

    def __init__(self) -> None:
        self.client = boto3.client("secretsmanager")

    def read(self, name: str) -> str | None:
        try:
            return self.client.get_secret_value(SecretId=name).get("SecretString")
        except ClientError as error:
            # A secret nobody has written to has no current version.
            missing = error.response["Error"]["Code"] == "ResourceNotFoundException"
            if missing and self._exists(name):
                return None
            raise

    def write(self, name: str, value: str) -> None:
        self.client.put_secret_value(SecretId=name, SecretString=value)

    def _exists(self, name: str) -> bool:
        try:
            self.client.describe_secret(SecretId=name)
        except ClientError:
            return False
        return True
