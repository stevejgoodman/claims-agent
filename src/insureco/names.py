"""Every deployed name, each written once, for the CDK app and the code alike."""

PROJECT = "insureco"
PROJECT_TAG = "project"
DATABASE = "insureco"
APP, AGENT, MEMORY = "insureco_app", "insureco_agent", "insureco_memory"
ROLES = (APP, AGENT, MEMORY)
DIRECT, GATEWAY = "direct", "gateway"
ROUTES = (DIRECT, GATEWAY)
ENV_VARIABLE = "INSURECO_ENV"
# Where the Gateway's app target finds the app: its Function URL.
APP_URL_VARIABLE = "INSURECO_APP_URL"
APP_URL_OUTPUT = "AppUrl"
USER_POOL_OUTPUT = "CognitoUserPoolId"
CLIENT_ID_OUTPUT = "CognitoClientId"
TOKEN_URL_OUTPUT = "CognitoTokenUrl"  # noqa: S105 (an output's name)
GATEWAY_URL_OUTPUT = "GatewayUrl"
DATA_STACK, APP_STACK = "data", "app"
# The Gateway's targets, and how it names their tools: `context___lookup_term`.
APP_TARGET, CONTEXT_TARGET, MEMORY_TARGET = "app", "context", "memory"
TOOL_SEPARATOR = "___"
# The Cognito resource server is the project, and the agent's one scope on it.
AGENT_SCOPE = "agent"


def stack_name(env_name: str, part: str) -> str:
    """A stack's name, such as `insureco-dev-app`."""
    return f"{PROJECT}-{env_name}-{part}"


def database_secret(env_name: str, role: str) -> str:
    """The secret holding a database role's URL, which db-init fills."""
    return f"{PROJECT}-{env_name}/database/{role}"


def agent_key_secret(env_name: str, route: str) -> str:
    """The secret holding the agent key for a route, which the app stack generates."""
    return f"{PROJECT}-{env_name}/agent-key/{route}"


def gateway_name(env_name: str) -> str:
    """The Gateway's name, such as `insureco-dev-gateway`."""
    return f"{PROJECT}-{env_name}-gateway"


def tool_name(target: str, operation: str) -> str:
    """A tool as the Gateway names it, such as `app___get_claim`."""
    return f"{target}{TOOL_SEPARATOR}{operation}"


def agent_scope() -> str:
    """The scope a token for the agent's client asks for: `insureco/agent`."""
    return f"{PROJECT}/{AGENT_SCOPE}"


def gateway_log_group(env_name: str) -> str:
    """The log group the Gateway's application logs are delivered to."""
    return f"/aws/vendedlogs/bedrock-agentcore/gateway/{gateway_name(env_name)}"


def openai_key_secret(env_name: str) -> str:
    """The secret holding the OpenAI key for memory's embeddings, put in by hand."""
    return f"{PROJECT}-{env_name}/openai-key"


def operation_of(tool: str) -> str:
    """The operation a Gateway tool's name calls: `lookup_term` for
    `context___lookup_term`."""
    return tool.partition(TOOL_SEPARATOR)[2]
