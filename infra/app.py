"""The CDK app: the account stack and one data stack for the chosen env.

Run with ``-c env=dev``. The stacks' account and region come from the
credentials in use (``CDK_DEFAULT_ACCOUNT`` and ``CDK_DEFAULT_REGION``).
"""

import os

import aws_cdk as cdk
import local_config
from account_stack import InsurecoAccount
from data_stack import InsurecoData

from insureco.names import PROJECT, stack_name

ENVS = ("dev",)


def build(app: cdk.App) -> None:
    """Add the stacks and tags to ``app``."""
    env_name = app.node.try_get_context("env")
    if env_name not in ENVS:
        raise SystemExit(f"Pass -c env=<one of {', '.join(ENVS)}>")
    config = local_config.load()  # refuses when local.json is missing or wrong
    env = cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION"),
    )
    InsurecoAccount(
        app,
        "InsurecoAccount",
        stack_name=f"{PROJECT}-account",
        env=env,
        budget_email=config.budget_email,
        transaction_search=app.node.try_get_context("transactionSearch") != "skip",
    )
    InsurecoData(
        app,
        "InsurecoDevData",
        stack_name=stack_name(env_name, "data"),
        env=env,
        env_name=env_name,
        config=config,
        termination_protection=True,
    )
    cdk.Tags.of(app).add("project", PROJECT)
    cdk.Tags.of(app).add("env", env_name)


if __name__ == "__main__":
    app = cdk.App()
    build(app)
    app.synth()
