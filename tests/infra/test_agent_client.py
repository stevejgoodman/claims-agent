"""``insureco-dev-app``'s Cognito pieces: the agent's client and its trigger."""

from pathlib import Path
from typing import Any

import aws_cdk as cdk
from app import BUNDLING_STACKS
from app_stack import InsurecoApp
from aws_cdk.assertions import Template

from insureco.names import CLIENT_ID_OUTPUT, TOKEN_URL_OUTPUT, USER_POOL_OUTPUT

PRE_TOKEN = Path(__file__).parents[2] / "infra" / "pre_token.py"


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


def one(found: Template, kind: str) -> tuple[str, dict[str, Any]]:
    resources = found.find_resources(kind)
    assert len(resources) == 1, kind
    logical_id, resource = next(iter(resources.items()))
    return logical_id, resource["Properties"]


def test_the_pool_is_on_essentials_with_the_v3_trigger():
    found = template()
    _, pool = one(found, "AWS::Cognito::UserPool")
    trigger = pool["LambdaConfig"]["PreTokenGenerationConfig"]
    function = found.find_resources("AWS::Lambda::Function")[
        trigger["LambdaArn"]["Fn::GetAtt"][0]
    ]["Properties"]

    assert pool["UserPoolTier"] == "ESSENTIALS"
    assert pool["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] is True
    assert trigger["LambdaVersion"] == "V3_0"
    assert function["Code"]["ZipFile"] == PRE_TOKEN.read_text()
    assert function["Handler"] == "index.handler"


def test_one_resource_server_and_one_client_with_only_client_credentials():
    found = template()
    _, server = one(found, "AWS::Cognito::UserPoolResourceServer")
    _, client = one(found, "AWS::Cognito::UserPoolClient")

    assert server["Identifier"] == "insureco"
    assert client["GenerateSecret"] is True
    assert client["AllowedOAuthFlows"] == ["client_credentials"]
    assert client["ExplicitAuthFlows"] == ["ALLOW_REFRESH_TOKEN_AUTH"]
    assert client["AllowedOAuthScopes"] == [
        {
            "Fn::Join": [
                "",
                [
                    {
                        "Ref": next(
                            iter(
                                found.find_resources(
                                    "AWS::Cognito::UserPoolResourceServer"
                                )
                            )
                        )
                    },
                    "/agent",
                ],
            ]
        }
    ]
    assert client["AccessTokenValidity"] == 60
    assert client["TokenValidityUnits"] == {"AccessToken": "minutes"}


def test_the_domain_prefix_is_insureco_dev_and_a_suffix():
    _, domain = one(template(), "AWS::Cognito::UserPoolDomain")

    prefix, suffix = domain["Domain"]["Fn::Join"][1]
    assert prefix == "insureco-dev-"
    uuid = {"Fn::Select": [2, {"Fn::Split": ["/", {"Ref": "AWS::StackId"}]}]}
    assert suffix == {"Fn::Select": [0, {"Fn::Split": ["-", uuid]}]}


def test_the_pool_client_and_token_url_are_outputs():
    outputs = template().find_outputs("*")

    for name in (USER_POOL_OUTPUT, CLIENT_ID_OUTPUT, TOKEN_URL_OUTPUT):
        assert name in outputs
    assert "/oauth2/token" in str(outputs[TOKEN_URL_OUTPUT]["Value"])
