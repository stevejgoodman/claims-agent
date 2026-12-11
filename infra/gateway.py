"""The Gateway's pieces in ``insureco-<env>-app``: the agent's Cognito client, which
mints a token per attempt carrying its claim and customer (ADR 0002), the context
and memory functions the Gateway invokes as its Lambda targets, and the Gateway."""

from dataclasses import dataclass
from pathlib import Path
from typing import cast

import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk import aws_secretsmanager as secretsmanager
from bundle import CONTEXT_ZIP, MEMORY_ZIP, PYTHONPATH, RUNTIME, Bundle, lambda_code
from constructs import Construct
from log_groups import week_of_logs
from tool_schemas import context_schema, memory_schema

from backend.agent_key import API_KEY_HEADER
from backend.gateway_openapi import gateway_openapi
from backend.main import make_app
from insureco.names import (
    AGENT_SCOPE,
    APP_TARGET,
    CLIENT_ID_OUTPUT,
    CONTEXT_TARGET,
    ENV_VARIABLE,
    GATEWAY_URL_OUTPUT,
    MEMORY,
    MEMORY_TARGET,
    PROJECT,
    TOKEN_URL_OUTPUT,
    USER_POOL_OUTPUT,
    database_secret,
    gateway_log_group,
    gateway_name,
    openai_key_secret,
)

PRE_TOKEN = Path(__file__).with_name("pre_token.py")
TOKEN_LIFETIME = cdk.Duration.minutes(60)
TARGET_CONCURRENCY = 5
CONTEXT_MEMORY_MB, CONTEXT_TIMEOUT = 512, cdk.Duration.seconds(30)
MEMORY_MEMORY_MB, MEMORY_TIMEOUT = 1024, cdk.Duration.seconds(60)
# A client-credentials client has no sign-in flow; refresh is the least Cognito takes.
AUTH_FLOWS = ["ALLOW_REFRESH_TOKEN_AUTH"]


def domain_suffix(stack: cdk.Stack) -> str:
    """The first block of the stack's own UUID, which keeps the domain unique in
    the account without naming it."""
    uuid = cdk.Fn.select(2, cdk.Fn.split("/", stack.stack_id))
    return cdk.Fn.select(0, cdk.Fn.split("-", uuid))


class AgentClient(Construct):
    """A user pool on the Essentials plan with one resource server and one
    confidential client that only has client credentials, and the trigger that puts
    an attempt's claim and customer into its token."""

    def __init__(self, scope: Construct, construct_id: str, *, env_name: str) -> None:
        super().__init__(scope, construct_id)
        stack = cdk.Stack.of(self)
        trigger = lambda_.Function(
            self,
            "PreToken",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=lambda_.Code.from_inline(PRE_TOKEN.read_text()),
            handler="index.handler",
            log_group=week_of_logs(self, "PreTokenLogs"),
        )
        self.pool = cognito.UserPool(
            self,
            "Pool",
            feature_plan=cognito.FeaturePlan.ESSENTIALS,
            removal_policy=cdk.RemovalPolicy.DESTROY,
        )
        self.pool.add_trigger(
            cognito.UserPoolOperation.PRE_TOKEN_GENERATION_CONFIG,
            trigger,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            cognito.LambdaVersion.V3_0,
        )
        agent_scope = cognito.ResourceServerScope(
            scope_name=AGENT_SCOPE, scope_description="The claim agent's Gateway calls"
        )
        server = self.pool.add_resource_server(
            "ResourceServer", identifier=PROJECT, scopes=[agent_scope]
        )
        self.client = self.pool.add_client(
            "Client",
            generate_secret=True,
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(client_credentials=True),
                scopes=[cognito.OAuthScope.resource_server(server, agent_scope)],
            ),
            access_token_validity=TOKEN_LIFETIME,
        )
        client = cast(cognito.CfnUserPoolClient, self.client.node.default_child)
        client.explicit_auth_flows = AUTH_FLOWS
        domain = self.pool.add_domain(
            "Domain",
            cognito_domain=cognito.CognitoDomainOptions(
                domain_prefix=f"{PROJECT}-{env_name}-{domain_suffix(stack)}"
            ),
        )
        cdk.CfnOutput(stack, USER_POOL_OUTPUT, value=self.pool.user_pool_id)
        cdk.CfnOutput(stack, CLIENT_ID_OUTPUT, value=self.client.user_pool_client_id)
        cdk.CfnOutput(
            stack, TOKEN_URL_OUTPUT, value=f"{domain.base_url()}/oauth2/token"
        )


class LambdaTargets(Construct):
    """The context layer's function, which needs nothing but its own files, and
    memory's, which reads its database URL and the OpenAI key, each from a secret.
    The OpenAI key's secret is made empty, to be put in by hand."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        reserve_concurrency: bool,
    ) -> None:
        super().__init__(scope, construct_id)
        reserved = TARGET_CONCURRENCY if reserve_concurrency else None
        self.context = lambda_.Function(
            self,
            "Context",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=lambda_code(Bundle(CONTEXT_ZIP)),
            handler="context_layer.lambda_handler.handler",
            memory_size=CONTEXT_MEMORY_MB,
            timeout=CONTEXT_TIMEOUT,
            reserved_concurrent_executions=reserved,
            tracing=lambda_.Tracing.ACTIVE,
            environment={"PYTHONPATH": PYTHONPATH},
            log_group=week_of_logs(self, "ContextLogs"),
        )
        self.memory = lambda_.Function(
            self,
            "Memory",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=lambda_code(Bundle(MEMORY_ZIP)),
            handler="memory_store.lambda_handler.handler",
            memory_size=MEMORY_MEMORY_MB,
            timeout=MEMORY_TIMEOUT,
            reserved_concurrent_executions=reserved,
            tracing=lambda_.Tracing.ACTIVE,
            environment={ENV_VARIABLE: env_name, "PYTHONPATH": PYTHONPATH},
            log_group=week_of_logs(self, "MemoryLogs"),
        )
        openai_key = secretsmanager.CfnSecret(
            self,
            "OpenAiKey",
            name=openai_key_secret(env_name),
            description="The OpenAI key for memory's embeddings, put in by hand",
        )
        secretsmanager.Secret.from_secret_complete_arn(
            self, "OpenAiKeyRead", openai_key.ref
        ).grant_read(self.memory)
        secretsmanager.Secret.from_secret_name_v2(
            self, "MemoryDatabaseUrl", database_secret(env_name, MEMORY)
        ).grant_read(self.memory)


PLACEHOLDER_POLICY = """// Phase 2's placeholder: it permits the agent's client on every
// tool, and the engine runs in LOG_ONLY mode. The rules a later effort writes,
// for ENFORCE:
// 1. Allow only the 13 model tools and app___pay_claim.
// 2. Allow only the agent's client.
// 3. context.input.claim_id and context.input.customer_id must match the token's
//    claim_id and customer_id, each read guarded by hasTag. The context layer's
//    tools have no scope.
// 4. Forbid app___pay_claim when
//    context.input.amount.greaterThan(decimal("1000.0")): an OpenAPI number is
//    a Cedar decimal.
permit(
  principal is AgentCore::OAuthUser,
  action,
  resource == AgentCore::Gateway::"{gateway}"
) when {{
  principal.hasTag("client_id") && principal.getTag("client_id") == "{client}"
}};"""


def host_of(url: str) -> str:
    """A Function URL's host: CloudFormation gives the URL with a trailing slash,
    and every path in the OpenAPI file starts with one."""
    return cdk.Fn.select(2, cdk.Fn.split("/", url))


def app_openapi(stack: cdk.Stack, app_url: str) -> str:
    """The app target's OpenAPI file, made at synth from the app's own routes, with
    the Function URL as its server, which CloudFormation fills in."""
    document = gateway_openapi(make_app(), f"https://{host_of(app_url)}")
    return stack.to_json_string(document)


@dataclass(frozen=True)
class Backends:
    """What the Gateway's targets reach: the app at its Function URL with the
    gateway key, and the two Lambda targets."""

    app_url: str
    gateway_key: secretsmanager.Secret
    targets: LambdaTargets


class AgentGateway(Construct):
    """The Gateway: Cognito tokens from the agent's client in, three targets out,
    its logs and traces, and a Policy engine in LOG_ONLY with a placeholder
    policy."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        client: AgentClient,
        backends: Backends,
    ) -> None:
        super().__init__(scope, construct_id)
        stack = cdk.Stack.of(self)
        engine = agentcore.PolicyEngine(
            self,
            "PolicyEngine",
            policy_engine_name=snake(f"{gateway_name(env_name)}_policies"),
        )
        self.gateway = agentcore.Gateway(
            self,
            "Gateway",
            gateway_name=gateway_name(env_name),
            authorizer_configuration=agentcore.GatewayAuthorizer.using_cognito(
                user_pool=client.pool, allowed_clients=[client.client]
            ),
            protocol_configuration=agentcore.McpProtocolConfiguration(),
            exception_level=agentcore.GatewayExceptionLevel.DEBUG,
            policy_engine_configuration=agentcore.GatewayPolicyEngineConfig(
                policy_engine=engine, mode=agentcore.PolicyEngineMode.LOG_ONLY
            ),
        )
        # The L2 grants AgentCore Identity's secrets by prefix; the Deny below
        # narrows that to the one secret holding the key's copy.
        cdk.Annotations.of(self.gateway).acknowledge_warning(
            "aws-cdk-lib.aws-bedrockagentcore:wildcardSecretArnGrant",
            "Narrowed by a Deny on every secret but the key's copy",
        )
        provider = agentcore.ApiKeyCredentialProvider(
            self,
            "AppKey",
            api_key_credential_provider_name=f"{gateway_name(env_name)}-app-key",
            api_key=backends.gateway_key.secret_value,
        )
        self.read_only_the_keys_copy(provider)
        app_target = self.gateway.add_open_api_target(
            "App",
            gateway_target_name=APP_TARGET,
            api_schema=agentcore.ApiSchema.from_inline(
                app_openapi(stack, backends.app_url)
            ),
            credential_provider_configurations=[
                agentcore.GatewayCredentialProvider.from_api_key_identity(
                    provider,
                    credential_location=agentcore.ApiKeyCredentialLocation.header(
                        credential_parameter_name=API_KEY_HEADER
                    ),
                )
            ],
            validate_open_api_schema=False,
        )
        # The L2 puts "Bearer " before the key, and the app takes the key alone.
        cast(
            agentcore.CfnGatewayTarget, app_target.node.default_child
        ).add_property_deletion_override(
            "CredentialProviderConfigurations.0.CredentialProvider"
            ".ApiKeyCredentialProvider.CredentialPrefix"
        )
        self.gateway.add_lambda_target(
            "Context",
            gateway_target_name=CONTEXT_TARGET,
            lambda_function=backends.targets.context,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            tool_schema=context_schema(),
        )
        self.gateway.add_lambda_target(
            "Memory",
            gateway_target_name=MEMORY_TARGET,
            lambda_function=backends.targets.memory,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            tool_schema=memory_schema(),
        )
        agentcore.Policy(
            self,
            "Placeholder",
            policy_engine=engine,
            policy_name=snake(f"{gateway_name(env_name)}_placeholder"),
            statement=agentcore.PolicyStatement.from_cedar(
                PLACEHOLDER_POLICY.format(
                    gateway=self.gateway.gateway_arn,
                    client=client.client.user_pool_client_id,
                )
            ),
            validation_mode=agentcore.PolicyValidationMode.IGNORE_ALL_FINDINGS,
        )
        self.deliver_logs_and_traces(env_name)
        # A Gateway made here always has its URL; only an imported one may not.
        url = cast(str, self.gateway.gateway_url)
        cdk.CfnOutput(stack, GATEWAY_URL_OUTPUT, value=url)

    def read_only_the_keys_copy(
        self, provider: agentcore.ApiKeyCredentialProvider
    ) -> None:
        """Deny the role every secret but the one AgentCore Identity keeps the
        key's copy in. The L2's own ARN for it is the whole object, so the
        secret's ARN is read from CloudFormation's nested attribute."""
        provider_resource = cast(
            agentcore.CfnApiKeyCredentialProvider, provider.node.default_child
        )
        keys_copy = cdk.Fn.get_att(
            provider_resource.logical_id, "ApiKeySecretArn.SecretArn"
        ).to_string()
        self.gateway.role.add_to_principal_policy(
            iam.PolicyStatement(
                effect=iam.Effect.DENY,
                actions=["secretsmanager:GetSecretValue"],
                not_resources=[keys_copy],
            )
        )
        # The resource's registry schema defines this nested attribute; CDK's
        # validator knows only the documented top-level ones.
        cdk.Validations.of(self.gateway).acknowledge(
            cdk.Acknowledgment(
                id="CloudFormation-Validate::E9004",
                reason="ApiKeySecretArn.SecretArn is in the resource's registry schema",
            )
        )

    def deliver_logs_and_traces(self, env_name: str) -> None:
        """Send the Gateway's logs to a log group kept 7 days, and its traces to
        X-Ray, where Transaction Search puts its spans and policy decisions."""
        name = self.gateway.gateway_name
        logs_group = week_of_logs(self, "GatewayLogs", gateway_log_group(env_name))
        logs_to = logs.CfnDeliveryDestination(
            self,
            "ApplicationLogsDestination",
            name=f"{name}-application_logs",
            destination_resource_arn=logs_group.log_group_arn,
        )
        traces_to = logs.CfnDeliveryDestination(
            self,
            "TracesDestination",
            name=f"{name}-traces",
            delivery_destination_type="XRAY",
        )
        destinations = {"APPLICATION_LOGS": logs_to, "TRACES": traces_to}
        for log_type, destination in destinations.items():
            kind = log_type.title().replace("_", "")
            source = logs.CfnDeliverySource(
                self,
                f"{kind}Source",
                name=f"{name}-{log_type.lower()}",
                log_type=log_type,
                resource_arn=self.gateway.gateway_arn,
            )
            logs.CfnDelivery(
                self,
                f"{kind}Delivery",
                delivery_source_name=source.ref,
                delivery_destination_arn=destination.attr_arn,
            )


def snake(name: str) -> str:
    """A name in the form a Policy engine and a Policy take: no hyphens."""
    return name.replace("-", "_")
