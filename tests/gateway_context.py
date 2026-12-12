"""A stand-in for the context the Gateway invokes a Lambda target with."""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ClientContext:
    custom: dict[str, Any] = field(default_factory=dict)


@dataclass
class GatewayContext:
    client_context: ClientContext


def gateway_context(tool: str) -> GatewayContext:
    """The context of a call to a tool, named as the Gateway names it."""
    return GatewayContext(
        ClientContext(
            {
                "bedrockAgentCoreMessageVersion": "1.0",
                "bedrockAgentCoreGatewayId": "insureco-dev-gateway",
                "bedrockAgentCoreTargetId": "TARGET1",
                "bedrockAgentCoreToolName": tool,
            }
        )
    )
