"""The Gateway's pieces in ``insureco-<env>-app``: the agent's Cognito client, which
mints a token per attempt carrying its claim and customer (ADR 0002)."""

from pathlib import Path
from typing import cast

import aws_cdk as cdk
from app_bundle import RUNTIME
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_lambda as lambda_
from constructs import Construct
from log_groups import week_of_logs

from insureco.names import (
    CLIENT_ID_OUTPUT,
    PROJECT,
    TOKEN_URL_OUTPUT,
    USER_POOL_OUTPUT,
)

PRE_TOKEN = Path(__file__).with_name("pre_token.py")
TOKEN_LIFETIME = cdk.Duration.minutes(60)
SCOPE = "agent"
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
            scope_name=SCOPE, scope_description="The claim agent's Gateway calls"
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
