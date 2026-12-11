"""``insureco-dev-app``'s Gateway: inbound tokens, three targets, DEBUG errors, its
logs and traces, its role, and a placeholder Policy in LOG_ONLY."""

import json
from typing import Any

from aws_cdk.assertions import Template

from insureco.names import gateway_log_group
from tests.infra.dev_app import actions_of, function_with, role_statements, template

GATEWAY_LOGS = gateway_log_group("dev")
APP_OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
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
    assert "SearchType" not in gateway["ProtocolConfiguration"]["Mcp"]
    assert gateway["PolicyEngineConfiguration"]["Mode"] == "LOG_ONLY"
    engine = ref_of(found, "AWS::BedrockAgentCore::PolicyEngine")
    assert gateway["PolicyEngineConfiguration"]["Arn"] == {
        "Fn::GetAtt": [engine, "PolicyEngineArn"]
    }


def test_the_app_target_is_the_six_operations_at_the_function_url():
    found = template()
    app = targets(found)["app"]
    payload = app["TargetConfiguration"]["Mcp"]["OpenApiSchema"]["InlinePayload"]
    parts = payload["Fn::Join"][1]
    text = "".join(part if isinstance(part, str) else '"HOST"' for part in parts)
    document = json.loads(text.replace('https://"HOST"', "https://HOST"))
    operations = {
        operation["operationId"]
        for methods in document["paths"].values()
        for operation in methods.values()
    }

    assert operations == APP_OPERATIONS
    assert document["servers"] == [{"url": "https://HOST"}]
    assert "FunctionUrl" in json.dumps(parts)


def test_the_app_target_sends_the_gateway_key_as_x_api_key_with_no_prefix():
    found = template()
    provider_id, provider = one(
        found, "AWS::BedrockAgentCore::ApiKeyCredentialProvider"
    )
    gateway_key = next(
        logical_id
        for logical_id, secret in found.find_resources(
            "AWS::SecretsManager::Secret"
        ).items()
        if secret["Properties"].get("Name") == "insureco-dev/agent-key/gateway"
    )
    [credentials] = targets(found)["app"]["CredentialProviderConfigurations"]
    api_key = credentials["CredentialProvider"]["ApiKeyCredentialProvider"]

    assert {"Ref": gateway_key} in provider["ApiKey"]["Fn::Join"][1]
    assert credentials["CredentialProviderType"] == "API_KEY"
    assert api_key["CredentialLocation"] == "HEADER"
    assert api_key["CredentialParameterName"] == "X-API-Key"
    assert "CredentialPrefix" not in api_key
    assert api_key["ProviderArn"] == {
        "Fn::GetAtt": [provider_id, "CredentialProviderArn"]
    }


def test_the_context_and_memory_targets_are_the_two_functions():
    found = template()
    by_name = targets(found)
    context = function_with(found, "context_layer.lambda_handler.handler")
    memory = function_with(found, "memory_store.lambda_handler.handler")

    assert set(by_name) == {"app", "context", "memory"}
    for name, function in (("context", context), ("memory", memory)):
        lambda_target = by_name[name]["TargetConfiguration"]["Mcp"]["Lambda"]
        function_id = next(
            logical_id
            for logical_id, resource in found.find_resources(
                "AWS::Lambda::Function"
            ).items()
            if resource["Properties"] == function
        )
        assert lambda_target["LambdaArn"] == {"Fn::GetAtt": [function_id, "Arn"]}
        assert lambda_target["ToolSchema"]["InlinePayload"]
        assert by_name[name]["CredentialProviderConfigurations"] == [
            {"CredentialProviderType": "GATEWAY_IAM_ROLE"}
        ]


def test_the_role_invokes_only_the_two_functions_and_reads_none_of_our_secrets():
    found = template()
    _, gateway = one(found, "AWS::BedrockAgentCore::Gateway")
    statements = role_statements(found, gateway["RoleArn"])
    invoked = [
        str(statement["Resource"])
        for statement in statements
        if "lambda:InvokeFunction" in actions_of(statement)
    ]
    secrets = [
        statement
        for statement in statements
        if any(a.startswith("secretsmanager:") for a in actions_of(statement))
        and statement["Effect"] == "Allow"
    ]
    denied = [statement for statement in statements if statement["Effect"] == "Deny"]
    provider_id = ref_of(found, "AWS::BedrockAgentCore::ApiKeyCredentialProvider")

    assert len(invoked) == 2
    assert any("LambdaTargetsContext" in resource for resource in invoked)
    assert any("LambdaTargetsMemory" in resource for resource in invoked)
    assert len(secrets) == 1
    assert actions_of(secrets[0]) == ["secretsmanager:GetSecretValue"]
    assert "secret:bedrock-agentcore-identity!*" in str(secrets[0]["Resource"])
    assert len(denied) == 1
    assert actions_of(denied[0]) == ["secretsmanager:GetSecretValue"]
    assert denied[0]["NotResource"] == {
        "Fn::GetAtt": [provider_id, "ApiKeySecretArn.SecretArn"]
    }
    for statement in statements:
        assert "insureco-dev/" not in str(statement.get("Resource"))
        assert "*" not in actions_of(statement)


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
    assert "principal is AgentCore::OAuthUser" in cedar
    assert 'principal.hasTag("client_id")' in cedar
    assert {"Ref": ref_of(found, "AWS::Cognito::UserPoolClient")} in parts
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
