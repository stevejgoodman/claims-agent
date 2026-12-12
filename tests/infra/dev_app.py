"""``insureco-dev-app`` as its template, for the tests that read it."""

from typing import Any

import aws_cdk as cdk
from app import BUNDLING_STACKS
from app_stack import InsurecoApp
from aws_cdk.assertions import Template


def template(reserve_concurrency: bool = True) -> Template:
    """The dev app stack's template, synthed without bundling any zip."""
    app = cdk.App(context={BUNDLING_STACKS: []})
    stack = InsurecoApp(
        app,
        "InsurecoDevApp",
        stack_name="insureco-dev-app",
        env=cdk.Environment(account="111111111111", region="us-east-1"),
        env_name="dev",
        reserve_concurrency=reserve_concurrency,
    )
    return Template.from_stack(stack)


def function_with(found: Template, handler: str) -> dict[str, Any]:
    """The properties of the one function with this handler."""
    functions = found.find_resources(
        "AWS::Lambda::Function", {"Properties": {"Handler": handler}}
    )
    assert len(functions) == 1, handler
    return next(iter(functions.values()))["Properties"]


def role_statements(found: Template, role: dict[str, Any]) -> list[dict[str, Any]]:
    """Every IAM statement in the policies attached to a role, given as the
    `Fn::GetAtt` that names it."""
    return [
        statement
        for policy in found.find_resources("AWS::IAM::Policy").values()
        if {"Ref": role["Fn::GetAtt"][0]} in policy["Properties"]["Roles"]
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]


def actions_of(statement: dict[str, Any]) -> list[str]:
    """A statement's actions, as a list."""
    actions = statement["Action"]
    return actions if isinstance(actions, list) else [actions]
