"""``insureco-dev-app``'s template: the function, its URL, its keys and its reads."""

from collections.abc import Mapping
from typing import Any

import aws_cdk as cdk
import pytest
from app import BUNDLING_STACKS, build
from app_stack import HANDLER, InsurecoApp
from aws_cdk.assertions import Template

from insureco.names import ROLES

DEV_APP_DATABASE = "insureco-dev/database/insureco_app"
KEYS = ("insureco-dev/agent-key/direct", "insureco-dev/agent-key/gateway")


def template() -> Template:
    app = cdk.App(context={BUNDLING_STACKS: []})
    stack = InsurecoApp(
        app,
        "InsurecoDevApp",
        stack_name="insureco-dev-app",
        env=cdk.Environment(account="111111111111", region="us-east-1"),
        env_name="dev",
    )
    return Template.from_stack(stack)


def only(resources: Mapping[str, Any]) -> dict[str, Any]:
    assert len(resources) == 1
    return next(iter(resources.values()))


def app_function(found: Template) -> dict[str, Any]:
    functions = found.find_resources(
        "AWS::Lambda::Function",
        {"Properties": {"Handler": HANDLER}},
    )
    return only(functions)["Properties"]


def test_the_function_has_the_briefs_settings():
    props = app_function(template())

    assert props["Architectures"] == ["arm64"]
    assert props["MemorySize"] == 1024
    assert props["Timeout"] == 60
    assert props["ReservedConcurrentExecutions"] == 10
    assert props["Handler"] == "backend.lambda_handler.handler"
    assert "VpcConfig" not in props
    assert props["LoggingConfig"]["ApplicationLogLevel"] == "INFO"


def test_its_environment_holds_the_env_name_and_nothing_secret():
    variables = app_function(template())["Environment"]["Variables"]

    assert variables == {
        "INSURECO_ENV": "dev",
        "PYTHONPATH": "/var/task/src:/var/runtime",
    }


def test_its_logs_are_kept_7_days():
    found = template()
    log_group_id = app_function(found)["LoggingConfig"]["LogGroup"]["Ref"]
    log_group = found.find_resources("AWS::Logs::LogGroup")[log_group_id]

    assert log_group["Properties"]["RetentionInDays"] == 7


def test_the_function_url_has_no_auth_and_is_an_output_not_an_export():
    found = template()
    url = only(found.find_resources("AWS::Lambda::Url"))
    outputs = found.find_outputs("*")

    assert url["Properties"]["AuthType"] == "NONE"
    invokes = found.find_resources(
        "AWS::Lambda::Permission",
        {
            "Properties": {
                "Action": "lambda:InvokeFunction",
                "InvokedViaFunctionUrl": True,
            }
        },
    )
    assert len(invokes) == 1
    assert set(outputs) == {
        "AppUrl",
        "CognitoUserPoolId",
        "CognitoClientId",
        "CognitoTokenUrl",
    }
    for output in outputs.values():
        assert "Export" not in output


def test_the_stack_generates_both_agent_keys():
    secrets = template().find_resources("AWS::SecretsManager::Secret")

    by_name = {s["Properties"]["Name"]: s["Properties"] for s in secrets.values()}
    assert set(by_name) == set(KEYS)
    for props in by_name.values():
        generated = props["GenerateSecretString"]
        assert generated["PasswordLength"] == 40
        assert generated["ExcludePunctuation"] is True


def secret_statements(found: Template) -> list[dict[str, Any]]:
    """Every IAM statement on the function's role that mentions Secrets Manager."""
    statements = []
    for policy in found.find_resources("AWS::IAM::Policy").values():
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]:
            actions = statement["Action"]
            actions = actions if isinstance(actions, list) else [actions]
            if any(action.startswith("secretsmanager:") for action in actions):
                statements.append(statement)
    return statements


def test_the_role_reads_only_its_own_three_secrets():
    found = template()
    statements = secret_statements(found)
    key_ids = set(found.find_resources("AWS::SecretsManager::Secret"))

    assert len(statements) == 3
    resources = [statement["Resource"] for statement in statements]
    assert sorted(
        resource["Ref"] for resource in resources if "Ref" in resource
    ) == sorted(key_ids)
    database_arns = [str(r) for r in resources if "Ref" not in r]
    assert len(database_arns) == 1
    assert f"secret:{DEV_APP_DATABASE}-??????" in database_arns[0]
    for statement in statements:
        assert set(statement["Action"]) == {
            "secretsmanager:GetSecretValue",
            "secretsmanager:DescribeSecret",
        }
    text = str(statements)
    for role in ROLES[1:]:
        assert role not in text


def test_bundle_skip_tells_cdk_to_bundle_no_stack(monkeypatch):
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)
    app = cdk.App(context={"env": "dev", "bundle": "skip"})

    build(app)

    assert app.node.try_get_context(BUNDLING_STACKS) == []


@pytest.mark.parametrize(
    ("context", "reserved"), [({}, 10), ({"reservedConcurrency": "off"}, None)]
)
def test_reserved_concurrency_is_10_unless_switched_off(monkeypatch, context, reserved):
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)
    app = cdk.App(context={"env": "dev", "bundle": "skip", **context})

    build(app)

    stack = app.node.find_child("InsurecoDevApp")
    assert isinstance(stack, cdk.Stack)
    props = app_function(Template.from_stack(stack))
    assert props.get("ReservedConcurrentExecutions") == reserved


def test_an_unknown_reserved_concurrency_value_is_refused(monkeypatch):
    monkeypatch.delenv("CDK_DEFAULT_ACCOUNT", raising=False)
    app = cdk.App(context={"env": "dev", "bundle": "skip", "reservedConcurrency": "no"})

    with pytest.raises(SystemExit, match="reservedConcurrency=off"):
        build(app)
