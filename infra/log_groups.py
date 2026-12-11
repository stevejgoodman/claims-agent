"""The stack's log groups: each kept 7 days and removed with the stack."""

import aws_cdk as cdk
from aws_cdk import aws_logs as logs
from constructs import Construct


def week_of_logs(scope: Construct, construct_id: str) -> logs.LogGroup:
    """A log group kept 7 days."""
    return logs.LogGroup(
        scope,
        construct_id,
        retention=logs.RetentionDays.ONE_WEEK,
        removal_policy=cdk.RemovalPolicy.DESTROY,
    )
