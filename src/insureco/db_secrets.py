"""Where `db-init` keeps each role's connection URL: Secrets Manager.

The rest of the package sees only the `Secrets` protocol, so tests use a fake and
boto3 is imported here alone.
"""

from typing import Protocol

import boto3
from botocore.exceptions import ClientError


class Secrets(Protocol):
    def read(self, name: str) -> str | None:
        """The secret's value, or None when it is empty."""

    def write(self, name: str, value: str) -> None:
        """Store ``value`` as the secret's newest version."""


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
