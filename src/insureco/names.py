"""Every deployed name, each written once, for the CDK app and the code alike."""

PROJECT = "insureco"
PROJECT_TAG = "project"
DATABASE = "insureco"
APP, AGENT, MEMORY = "insureco_app", "insureco_agent", "insureco_memory"
ROLES = (APP, AGENT, MEMORY)
DIRECT, GATEWAY = "direct", "gateway"
ROUTES = (DIRECT, GATEWAY)
ENV_VARIABLE = "INSURECO_ENV"
APP_URL_OUTPUT = "AppUrl"
USER_POOL_OUTPUT = "CognitoUserPoolId"
CLIENT_ID_OUTPUT = "CognitoClientId"
TOKEN_URL_OUTPUT = "CognitoTokenUrl"  # noqa: S105 (an output's name)
DATA_STACK, APP_STACK = "data", "app"
# How the Gateway names a target's tools: `context___lookup_term`.
TOOL_SEPARATOR = "___"


def stack_name(env_name: str, part: str) -> str:
    """A stack's name, such as `insureco-dev-app`."""
    return f"{PROJECT}-{env_name}-{part}"


def database_secret(env_name: str, role: str) -> str:
    """The secret holding a database role's URL, which db-init fills."""
    return f"{PROJECT}-{env_name}/database/{role}"


def agent_key_secret(env_name: str, route: str) -> str:
    """The secret holding the agent key for a route, which the app stack generates."""
    return f"{PROJECT}-{env_name}/agent-key/{route}"


def openai_key_secret(env_name: str) -> str:
    """The secret holding the OpenAI key for memory's embeddings, put in by hand."""
    return f"{PROJECT}-{env_name}/openai-key"


def operation_of(tool: str) -> str:
    """The operation a Gateway tool's name calls: `lookup_term` for
    `context___lookup_term`."""
    return tool.partition(TOOL_SEPARATOR)[2]
