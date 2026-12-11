"""What a deployed stack says about itself: its outputs, from CloudFormation."""

from typing import Protocol

import boto3
from botocore.exceptions import ClientError


class Deployed(Protocol):
    def output(self, stack: str, name: str) -> str | None:
        """A stack output's value, or None when the stack or the output is missing."""


class CloudFormation:
    """CloudFormation in the region and account of the current credentials."""

    def __init__(self) -> None:
        self.client = boto3.client("cloudformation")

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
