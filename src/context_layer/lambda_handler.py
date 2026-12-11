"""The context layer as the Gateway's `context` target."""

from typing import Any

from context_layer.tools import LOOKUPS
from insureco.lambda_target import call_tool


def handler(event: dict[str, Any], context: Any) -> Any:
    """Lambda's entry point: run the lookup the Gateway named."""
    return call_tool(LOOKUPS, event, context)
