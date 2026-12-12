"""What the Gateway's two Lambda targets share: the Gateway invokes a function with a
tool's inputs as the event and the tool's name in the client context, and a tool
that refuses raises with a plain sentence, which the Gateway hands back as the
tool's error."""

from collections.abc import Callable
from typing import Annotated, Any

from pydantic import StringConstraints, ValidationError, validate_call
from pydantic_core import to_jsonable_python

from insureco.names import operation_of

TOOL_NAME = "bedrockAgentCoreToolName"

Tools = dict[str, Callable[..., Any]]

# What a search takes, on either target: some words, with the spaces around them
# dropped.
Query = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ToolRefused(Exception):
    """A call the target can't take: a tool it doesn't have, or inputs that don't
    fit the tool."""


def plainly(error: ValidationError) -> str:
    """Each input that doesn't fit, and why, in one line."""
    return "; ".join(
        f"{'.'.join(str(part) for part in each['loc'])}: {each['msg']}"
        for each in error.errors(include_url=False)
    )


def call_tool(tools: Tools, event: dict[str, Any], context: Any) -> Any:
    """Call the tool the Gateway named on the event's inputs, checked against its
    signature, and return its answer as JSON values."""
    called = context.client_context.custom[TOOL_NAME]
    name = operation_of(called)
    tool = tools.get(name)
    if tool is None:
        raise ToolRefused(f"There is no tool {called} here.")
    try:
        answer = validate_call(tool)(**event)
    except ValidationError as error:
        raise ToolRefused(f"{name} can't take these inputs: {plainly(error)}") from None
    return to_jsonable_python(answer)
