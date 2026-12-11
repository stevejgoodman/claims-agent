"""What a deployed stack says about itself: its outputs, from CloudFormation, and
the secret of the Cognito client it made, which is never an output."""

from typing import Protocol

import boto3
from botocore.exceptions import ClientError


class Deployed(Protocol):
    def output(self, stack: str, name: str) -> str | None:
        """A stack output's value, or None when the stack or the output is missing."""

    def client_secret(self, pool_id: str, client_id: str) -> str | None:
        """A Cognito app client's secret, or None when it has none."""


class CloudFormation:
    """CloudFormation, and Cognito for the client secret, in the region and
    account of the current credentials."""

    def __init__(self) -> None:
        self.client = boto3.client("cloudformation")
        self.cognito = boto3.client("cognito-idp")

    def client_secret(self, pool_id: str, client_id: str) -> str | None:
        """The client's secret, read from Cognito, so it never sits in a stack's
        outputs."""
        found = self.cognito.describe_user_pool_client(
            UserPoolId=pool_id, ClientId=client_id
        )
        return found["UserPoolClient"].get("ClientSecret")

    def output(self, stack: str, name: str) -> str | None:
        """A stack output's value. CloudFormation says a stack is missing only in
        a ValidationError's message."""
        try:
            found = self.client.describe_stacks(StackName=stack)["Stacks"]
        except ClientError as error:
            if "does not exist" in error.response["Error"]["Message"]:
                return None
            raise
        outputs = found[0].get("Outputs", [])
        return next((o["OutputValue"] for o in outputs if o["OutputKey"] == name), None)
