"""The Gateway's pieces in ``insureco-<env>-app``: the agent's Cognito client, which
mints a token per attempt carrying its claim and customer (ADR 0002), the app,
context and memory functions the Gateway invokes as its Lambda targets (ADR 0011),
and the Gateway."""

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
from bundle import (
    APP_TARGET_ZIP,
    CONTEXT_ZIP,
    MEMORY_ZIP,
    PYTHONPATH,
    RUNTIME,
    Bundle,
    lambda_code,
)
from constructs import Construct
from log_groups import week_of_logs
from tool_schemas import app_schema, context_schema, memory_schema

from insureco.names import (
    AGENT_SCOPE,
    APP_TARGET,
    APP_URL_VARIABLE,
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
# The app reserves this many copies, and so does the app target, which every app
# call through the Gateway passes through first.
APP_CONCURRENCY = 10
APP_TARGET_MEMORY_MB = 256
# Longer than the app's own 60 s, so the app's answer always gets back.
APP_TARGET_TIMEOUT = cdk.Duration.seconds(70)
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


@dataclass(frozen=True)
class AppAt:
    """The app as the app target's function reaches it: its Function URL and the
    gateway key's secret."""

    url: str
    gateway_key: secretsmanager.Secret


class LambdaTargets(Construct):
    """The app target's function, which sends each call on to the app's Function
    URL with the gateway key it reads from its secret; the context layer's, which
    needs nothing but its own files; and memory's, which reads its database URL
    and the OpenAI key, each from a secret. The OpenAI key's secret is made empty,
    to be put in by hand."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        app: AppAt,
        reserve_concurrency: bool,
    ) -> None:
        super().__init__(scope, construct_id)
        reserved = TARGET_CONCURRENCY if reserve_concurrency else None
        self.app = lambda_.Function(
            self,
            "App",
            runtime=RUNTIME,
            architecture=lambda_.Architecture.ARM_64,
            code=lambda_code(Bundle(APP_TARGET_ZIP)),
            handler="app_target.lambda_handler.handler",
            memory_size=APP_TARGET_MEMORY_MB,
            timeout=APP_TARGET_TIMEOUT,
            reserved_concurrent_executions=(
                APP_CONCURRENCY if reserve_concurrency else None
            ),
            tracing=lambda_.Tracing.ACTIVE,
            environment={
                ENV_VARIABLE: env_name,
                APP_URL_VARIABLE: app.url,
                "PYTHONPATH": PYTHONPATH,
            },
            log_group=week_of_logs(self, "AppLogs"),
        )
        app.gateway_key.grant_read(self.app)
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
//    context.input.amount.greaterThan(decimal("1000.0")).
// It names the caller, whose id is the client id, and not the token's client_id
// tag: AWS Greenlight replays the logged calls with the caller's id but without
// its tags, so a tag test would read as allowing none of them.
permit(
  principal == AgentCore::OAuthUser::"{client}",
  action,
  resource == AgentCore::Gateway::"{gateway}"
);"""


class AgentGateway(Construct):
    """The Gateway: Cognito tokens from the agent's client in, three Lambda targets
    out, its logs and traces, and a Policy engine in LOG_ONLY with a placeholder
    policy."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        env_name: str,
        client: AgentClient,
        targets: LambdaTargets,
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
            # AgentCore refuses an empty MCP configuration. The first version
            # is the one our mcp client asks for.
            protocol_configuration=agentcore.McpProtocolConfiguration(
                supported_versions=[
                    agentcore.MCPProtocolVersion.MCP_2025_11_25,
                    agentcore.MCPProtocolVersion.MCP_2025_06_18,
                    agentcore.MCPProtocolVersion.MCP_2025_03_26,
                ]
            ),
            exception_level=agentcore.GatewayExceptionLevel.DEBUG,
            policy_engine_configuration=agentcore.GatewayPolicyEngineConfig(
                policy_engine=engine, mode=agentcore.PolicyEngineMode.LOG_ONLY
            ),
        )
        self.gateway.add_lambda_target(
            "App",
            gateway_target_name=APP_TARGET,
            lambda_function=targets.app,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            tool_schema=app_schema(),
        )
        self.gateway.add_lambda_target(
            "Context",
            gateway_target_name=CONTEXT_TARGET,
            lambda_function=targets.context,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            tool_schema=context_schema(),
        )
        self.gateway.add_lambda_target(
            "Memory",
            gateway_target_name=MEMORY_TARGET,
            lambda_function=targets.memory,  # ty: ignore[invalid-argument-type] (jsii's IFunction)
            tool_schema=memory_schema(),
        )
        self.grant_workload_token(env_name)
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

    def grant_workload_token(self, env_name: str) -> None:
        """Let the Gateway get its own workload identity token, which it does on
        every tool call, whatever the target. The construct grants this only with
        a credential provider, and our three Lambda targets use none (ADR 0011)."""
        stack = cdk.Stack.of(self)
        directory = (
            f"arn:{stack.partition}:bedrock-agentcore:{stack.region}:"
            f"{stack.account}:workload-identity-directory/default"
        )
        self.gateway.role.add_to_principal_policy(
            iam.PolicyStatement(
                actions=["bedrock-agentcore:GetWorkloadAccessToken"],
                resources=[
                    directory,
                    f"{directory}/workload-identity/{gateway_name(env_name)}-*",
                ],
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
