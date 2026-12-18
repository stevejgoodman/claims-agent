"""The Gateway route: the claim agent's tools and its payment as the AgentCore
Gateway's MCP tools, so its Policy sees every call. Each attempt sends a Cognito
token carrying its claim and customer, and each request carries the claim's
`traceparent`, so the Gateway's spans join the claim's trace, and the attempt's
policy session ID, so the Gateway policy can group the attempt's calls."""

import json
import uuid
from typing import Any

from langchain_mcp_adapters.sessions import McpHttpClientFactory
from mcp.types import CallToolResult, TextContent
from opentelemetry import propagate

from agent import settings
from agent.app import app_error, waited_out
from agent.mcp_calls import McpServer, Unauthorized
from agent.routes import PAY_CLAIM, GatewayFailed, Target, TargetError
from agent.tokens import AttemptToken, Cognito, cognito_from_environment
from agent.tools import APP_TOOLS, CONTEXT_TOOLS, search_memory
from insureco.app_operations import status_of
from insureco.names import GATEWAY, tool_name

# The header the Gateway policy groups one attempt's calls by, and the namespace an
# attempt's ID in it is made in.
POLICY_SESSION = "x-amzn-bedrock-agentcore-policy-session-id"
POLICY_SESSIONS = uuid.uuid5(uuid.NAMESPACE_DNS, "policy-sessions.insureco")


def expected_tools() -> set[str]:
    """Every tool the worker calls on the Gateway: the model's tools and the
    payment."""
    return {
        *(tool_name(Target.APP, tool.name) for tool in APP_TOOLS),
        tool_name(Target.APP, PAY_CLAIM),
        *(tool_name(Target.CONTEXT, tool.name) for tool in CONTEXT_TOOLS),
        tool_name(Target.MEMORY, search_memory.name),
    }


def text_of(result: CallToolResult) -> str:
    """The text a tool answered with."""
    return "".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )


def message_of(text: str) -> str:
    """An `isError` text without its wrapping: a Lambda target's exception comes
    back as Lambda's error JSON, with a stack trace, and only its message is kept,
    so the model sees the words the direct route gives it."""
    try:
        wrapped = json.loads(text)
    except ValueError:
        return text
    if isinstance(wrapped, dict) and isinstance(wrapped.get("errorMessage"), str):
        return wrapped["errorMessage"]
    return text


def error_of(text: str) -> Exception:
    """An `isError` result as the route raises it: the app's status and the
    Gateway's words, or the words alone when no app answered."""
    status = status_of(text)
    if status is not None:
        return app_error(status, text)
    return TargetError(text)


def policy_session_of(thread: str) -> str:
    """An attempt's policy session ID, made from its checkpoint thread, so a
    resumed attempt keeps it. The header takes only letters, digits and hyphens."""
    return str(uuid.uuid5(POLICY_SESSIONS, thread))


def trace_headers(token: str, session: str) -> dict[str, str]:
    """The headers for one request: the token, the policy session ID, and the
    current span's `traceparent`, when there is one."""
    headers = {"Authorization": f"Bearer {token}", POLICY_SESSION: session}
    propagate.inject(headers)
    return headers


class GatewayRoute:
    """The Gateway with one token and one policy session: the start-up check's,
    which carry no claim, or one attempt's, made by `for_claim`."""

    kind = GATEWAY

    def __init__(
        self,
        server: McpServer,
        cognito: Cognito,
        token: AttemptToken,
        policy_session: str,
    ):
        self.server = server
        self.cognito = cognito
        self.token = token
        self.policy_session = policy_session

    def for_claim(self, claim_id: str, customer_id: str, thread: str) -> "GatewayRoute":
        """The route for one attempt, with its own token, asked for when first
        used, and its own policy session."""
        metadata = {"claim_id": claim_id, "customer_id": customer_id}
        return GatewayRoute(
            self.server,
            self.cognito,
            AttemptToken(self.cognito, metadata),
            policy_session_of(thread),
        )

    def name(self, target: Target, operation: str) -> str:
        """Name a call as the Gateway names its tool: `app___get_claim`."""
        return tool_name(target, operation)

    def call(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one tool and return its answer, parsed from its JSON. An `isError`
        result is raised as an AppError or a TargetError, and a throttled app is
        waited out as on the direct route."""
        return waited_out(lambda: self.call_once(target, operation, inputs))

    def call_once(self, target: Target, operation: str, inputs: dict[str, Any]) -> Any:
        """Call one tool, once."""
        result = self.send(self.name(target, operation), inputs)
        text = text_of(result)
        if result.isError:
            raise error_of(message_of(text))
        try:
            return json.loads(text)
        except ValueError as error:
            raise GatewayFailed(f"The Gateway answered with no JSON: {text}") from error

    def send(self, name: str, inputs: dict[str, Any]) -> CallToolResult:
        """Send the call with the token, and once more with a fresh one if the
        Gateway turns it away."""
        try:
            return self.server.call(
                name, inputs, trace_headers(self.token.bearer(), self.policy_session)
            )
        except Unauthorized:
            pass
        try:
            return self.server.call(
                name, inputs, trace_headers(self.token.renew(), self.policy_session)
            )
        except Unauthorized as error:
            raise GatewayFailed(
                "The Gateway turned away a fresh token too: " + str(error)
            ) from error

    def check(self) -> None:
        """Get a token and list the Gateway's tools, and fail unless every tool the
        worker calls is there."""
        listed = self.server.tool_names(
            trace_headers(self.token.bearer(), self.policy_session)
        )
        missing = expected_tools() - listed
        if missing:
            raise GatewayFailed(
                "The Gateway is missing tools: " + ", ".join(sorted(missing))
            )


def gateway_from_environment(
    cognito: Cognito | None = None, client_factory: McpHttpClientFactory | None = None
) -> GatewayRoute | None:
    """The Gateway at GATEWAY_URL, read now and checked, or None when it isn't
    set. A Gateway that fails its check, or a Cognito setting that's missing,
    raises GatewayFailed: the worker never falls back to direct."""
    url = settings.gateway_url()
    if url is None:
        return None
    try:
        cognito = cognito or cognito_from_environment()
    except LookupError as error:
        raise GatewayFailed(str(error)) from error
    route = GatewayRoute(
        McpServer(url, client_factory),
        cognito,
        AttemptToken(cognito, {}),
        str(uuid.uuid4()),
    )
    route.check()
    return route
