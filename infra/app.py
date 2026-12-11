"""The CDK app: the account stack, and the data and app stacks for the chosen env.

Run with ``-c env=dev``. The stacks' account and region come from the
credentials in use (``CDK_DEFAULT_ACCOUNT`` and ``CDK_DEFAULT_REGION``).
"""

import os

import aws_cdk as cdk
import local_config
from account_stack import InsurecoAccount
from app_stack import InsurecoApp
from data_stack import InsurecoData

from insureco.names import APP_STACK, DATA_STACK, PROJECT, PROJECT_TAG, stack_name

ENVS = ("dev",)
# CDK's own setting for which stacks' assets to bundle; the CLI won't take it.
BUNDLING_STACKS = "aws:cdk:bundling-stacks"


def reserve_concurrency(app: cdk.App) -> bool:
    """Whether the app reserves concurrency: yes, unless -c reservedConcurrency=off."""
    value = app.node.try_get_context("reservedConcurrency")
    if value not in (None, "off"):
        raise SystemExit("Pass -c reservedConcurrency=off, or leave it out")
    return value is None


def build(app: cdk.App) -> None:
    """Add the stacks and tags to ``app``."""
    env_name = app.node.try_get_context("env")
    if env_name not in ENVS:
        raise SystemExit(f"Pass -c env=<one of {', '.join(ENVS)}>")
    if app.node.try_get_context("bundle") == "skip":
        app.node.set_context(BUNDLING_STACKS, [])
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
        stack_name=stack_name(env_name, DATA_STACK),
        env=env,
        env_name=env_name,
        config=config,
        termination_protection=True,
    )
    InsurecoApp(
        app,
        "InsurecoDevApp",
        stack_name=stack_name(env_name, APP_STACK),
        env=env,
        env_name=env_name,
        reserve_concurrency=reserve_concurrency(app),
    )
    cdk.Tags.of(app).add(PROJECT_TAG, PROJECT)
    cdk.Tags.of(app).add("env", env_name)


if __name__ == "__main__":
    app = cdk.App()
    build(app)
    app.synth()
