"""The CDK app: the account stack and one data stack for the chosen env.

Run with ``-c env=dev``. The stacks' account and region come from the
credentials in use (``CDK_DEFAULT_ACCOUNT`` and ``CDK_DEFAULT_REGION``).
"""

import aws_cdk as cdk
import local_config

ENVS = ("dev",)
PROJECT = "insureco"


def build(app: cdk.App) -> None:
    """Add the stacks and tags to ``app``."""
    env_name = app.node.try_get_context("env")
    if env_name not in ENVS:
        raise SystemExit(f"Pass -c env=<one of {', '.join(ENVS)}>")
    local_config.load()  # refuses early when local.json is missing or wrong
    cdk.Tags.of(app).add("project", PROJECT)
    cdk.Tags.of(app).add("env", env_name)


if __name__ == "__main__":
    app = cdk.App()
    build(app)
    app.synth()
