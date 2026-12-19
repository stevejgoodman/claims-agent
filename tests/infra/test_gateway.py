"""``insureco-dev-app``'s Gateway: inbound tokens, three Lambda targets, DEBUG
errors, its logs and traces, its role, and a placeholder Policy in LOG_ONLY."""

import json
from typing import Any

import pytest
from aws_cdk.assertions import Template

from insureco.app_operations import OPERATIONS
from insureco.names import gateway_log_group
from tests.infra.dev_app import actions_of, function_with, role_statements, template

GATEWAY_LOGS = gateway_log_group("dev")
APP_TARGET_HANDLER = "app_target.lambda_handler.handler"
HANDLERS = {
    "app": APP_TARGET_HANDLER,
    "context": "context_layer.lambda_handler.handler",
    "memory": "memory_store.lambda_handler.handler",
}


def one(found: Template, kind: str) -> tuple[str, dict[str, Any]]:
    resources = found.find_resources(kind)
    assert len(resources) == 1, kind
    logical_id, resource = next(iter(resources.items()))
    return logical_id, resource["Properties"]


def targets(found: Template) -> dict[str, dict[str, Any]]:
    return {
        target["Properties"]["Name"]: target["Properties"]
        for target in found.find_resources(
            "AWS::BedrockAgentCore::GatewayTarget"
        ).values()
    }


def ref_of(found: Template, kind: str) -> str:
    return one(found, kind)[0]


def test_tokens_come_only_from_the_agents_cognito_client():
    found = template()
    _, gateway = one(found, "AWS::BedrockAgentCore::Gateway")
    jwt = gateway["AuthorizerConfiguration"]["CustomJWTAuthorizer"]

    assert gateway["AuthorizerType"] == "CUSTOM_JWT"
    assert jwt["AllowedClients"] == [
        {"Ref": ref_of(found, "AWS::Cognito::UserPoolClient")}
    ]
    assert "/.well-known/openid-configuration" in str(jwt["DiscoveryUrl"])
    assert {"Ref": ref_of(found, "AWS::Cognito::UserPool")} in jwt["DiscoveryUrl"][
        "Fn::Join"
    ][1]


def test_errors_are_debug_semantic_search_is_off_and_the_policy_logs_only():
    found = template()
    _, gateway = one(found, "AWS::BedrockAgentCore::Gateway")

    assert gateway["Name"] == "insureco-dev-gateway"
    assert gateway["ExceptionLevel"] == "DEBUG"
    assert gateway["ProtocolType"] == "MCP"
    mcp = gateway["ProtocolConfiguration"]["Mcp"]
    assert "SearchType" not in mcp
    # AgentCore refuses an empty MCP configuration at deploy, though synth allows it.
    assert set(mcp["SupportedVersions"]) == {"2025-11-25", "2025-06-18", "2025-03-26"}
    assert gateway["PolicyEngineConfiguration"]["Mode"] == "LOG_ONLY"
    engine = ref_of(found, "AWS::BedrockAgentCore::PolicyEngine")
    assert gateway["PolicyEngineConfiguration"]["Arn"] == {
        "Fn::GetAtt": [engine, "PolicyEngineArn"]
    }


def function_id(found: Template, handler: str) -> str:
    """The logical id of the one function with this handler."""
    props = function_with(found, handler)
    return next(
        logical_id
        for logical_id, resource in found.find_resources(
            "AWS::Lambda::Function"
        ).items()
        if resource["Properties"] == props
    )


@pytest.mark.parametrize(("name", "handler"), HANDLERS.items())
def test_each_target_is_its_function_called_with_the_gateways_role(name, handler):
    found = template()
    lambda_target = targets(found)[name]["TargetConfiguration"]["Mcp"]["Lambda"]

    assert set(targets(found)) == set(HANDLERS)
    assert lambda_target["LambdaArn"] == {
        "Fn::GetAtt": [function_id(found, handler), "Arn"]
    }
    assert lambda_target["ToolSchema"]["InlinePayload"]
    assert targets(found)[name]["CredentialProviderConfigurations"] == [
        {"CredentialProviderType": "GATEWAY_IAM_ROLE"}
    ]


def test_the_app_target_lists_the_six_operations_and_no_openapi_is_left():
    found = template()
    app = targets(found)["app"]["TargetConfiguration"]["Mcp"]
    tools = {tool["Name"] for tool in app["Lambda"]["ToolSchema"]["InlinePayload"]}

    assert tools == set(OPERATIONS)
    assert "OpenApiSchema" not in json.dumps(found.to_json())
    assert not found.find_resources("AWS::BedrockAgentCore::ApiKeyCredentialProvider")


def test_the_app_function_reaches_the_function_url_with_only_the_gateway_key():
    found = template()
    props = function_with(found, APP_TARGET_HANDLER)
    gateway_key = next(
        logical_id
        for logical_id, secret in found.find_resources(
            "AWS::SecretsManager::Secret"
        ).items()
        if secret["Properties"].get("Name") == "insureco-dev/agent-key/gateway"
    )
    statements = role_statements(found, props["Role"])
    secrets = [
        statement
        for statement in statements
        if any(a.startswith("secretsmanager:") for a in actions_of(statement))
    ]

    assert props["Environment"]["Variables"]["INSURECO_APP_URL"] == {
        "Fn::GetAtt": [ref_of(found, "AWS::Lambda::Url"), "FunctionUrl"]
    }
    assert props["Environment"]["Variables"]["INSURECO_ENV"] == "dev"
    assert props["TracingConfig"] == {"Mode": "Active"}
    assert [statement["Resource"] for statement in secrets] == [{"Ref": gateway_key}]


def test_the_role_invokes_only_the_three_functions_and_reads_no_secret():
    found = template()
    _, gateway = one(found, "AWS::BedrockAgentCore::Gateway")
    statements = role_statements(found, gateway["RoleArn"])
    invoked = {
        json.dumps(statement["Resource"])
        for statement in statements
        if "lambda:InvokeFunction" in actions_of(statement)
    }

    for handler in HANDLERS.values():
        assert any(function_id(found, handler) in each for each in invoked)
    assert all(
        any(function_id(found, handler) in each for handler in HANDLERS.values())
        for each in invoked
    )
    for statement in statements:
        assert not any(a.startswith("secretsmanager:") for a in actions_of(statement))
        assert "*" not in actions_of(statement)


def test_the_role_may_get_a_workload_token_for_the_gateway_only():
    # The Gateway gets a workload identity token on every tool call, whatever
    # the target: without it, every call fails with AccessDenied.
    found = template()
    _, gateway = one(found, "AWS::BedrockAgentCore::Gateway")
    granted = [
        statement
        for statement in role_statements(found, gateway["RoleArn"])
        if "bedrock-agentcore:GetWorkloadAccessToken" in actions_of(statement)
    ]

    assert len(granted) == 1
    assert actions_of(granted[0]) == ["bedrock-agentcore:GetWorkloadAccessToken"]
    resources = json.dumps(granted[0]["Resource"])
    assert "workload-identity-directory/default" in resources
    assert "workload-identity/insureco-dev-gateway-*" in resources


def test_its_logs_are_kept_7_days_and_its_traces_go_to_x_ray():
    found = template()
    sources = {
        source["Properties"]["LogType"]: source["Properties"]
        for source in found.find_resources("AWS::Logs::DeliverySource").values()
    }
    destinations = found.find_resources("AWS::Logs::DeliveryDestination")
    deliveries = found.find_resources("AWS::Logs::Delivery")
    log_groups = found.find_resources(
        "AWS::Logs::LogGroup",
        {"Properties": {"LogGroupName": GATEWAY_LOGS}},
    )

    assert set(sources) == {"APPLICATION_LOGS", "TRACES"}
    for source in sources.values():
        assert source["ResourceArn"]["Fn::GetAtt"][1] == "GatewayArn"
    # A destination with no type delivers to CloudWatch Logs.
    kinds = {
        destination["Properties"].get("DeliveryDestinationType", "CWL")
        for destination in destinations.values()
    }
    assert kinds == {"CWL", "XRAY"}
    assert len(deliveries) == 2
    assert len(log_groups) == 1
    assert next(iter(log_groups.values()))["Properties"]["RetentionInDays"] == 7


def test_the_placeholder_policy_permits_the_agents_client_and_lists_the_rules():
    found = template()
    _, policy = one(found, "AWS::BedrockAgentCore::Policy")
    parts = policy["Definition"]["Cedar"]["Statement"]["Fn::Join"][1]
    cedar = "".join(part for part in parts if isinstance(part, str))

    assert policy["ValidationMode"] == "IGNORE_ALL_FINDINGS"
    assert "permit(" in cedar
    # The caller itself, not a tag: Greenlight's replay of the logged calls has
    # the caller's id but not its token's tags (ADR 0011).
    assert 'principal == AgentCore::OAuthUser::"' in cedar
    assert "hasTag" not in cedar.split("permit(")[1]
    client = parts.index({"Ref": ref_of(found, "AWS::Cognito::UserPoolClient")})
    assert parts[client - 1].endswith('principal == AgentCore::OAuthUser::"')
    for rule in (
        "13 model tools and app___pay_claim",
        "the agent's client",
        "context.input.claim_id and context.input.customer_id",
        'context.input.amount.greaterThan(decimal("1000.0"))',
    ):
        assert rule in cedar


def test_the_app_function_traces_with_x_ray_so_the_gateway_joins_its_trace():
    props = function_with(template(), "backend.lambda_handler.handler")

    assert props["TracingConfig"] == {"Mode": "Active"}


def test_the_gateway_url_is_an_output():
    outputs = template().find_outputs("GatewayUrl")

    assert outputs["GatewayUrl"]["Value"]["Fn::GetAtt"][1] == "GatewayUrl"
