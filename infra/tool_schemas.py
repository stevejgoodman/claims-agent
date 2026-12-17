"""The Gateway's tool schemas for its three Lambda targets, made at synth: the
context and memory targets' from the signatures their functions check inputs
against, and the app target's from the app's own routes.

The Gateway's schemas take only a type, a description, items, properties and the
required list, so an enum's values go into its description and other constraints
are left to the function's own check.
"""

from collections.abc import Callable
from typing import Any

from aws_cdk import aws_bedrockagentcore as agentcore
from pydantic import TypeAdapter

from backend.gateway_openapi import gateway_openapi
from backend.main import make_app
from context_layer.tools import LOOKUPS
from memory_store.lambda_handler import MemoryTarget


class UnsupportedInput(Exception):
    """An input the Gateway's schemas can't describe, such as an optional one."""


def definition(schema: dict[str, Any]) -> agentcore.SchemaDefinition:
    """One JSON schema, kept to what the Gateway takes."""
    if "type" not in schema:
        raise UnsupportedInput(f"The Gateway's schemas take only plain types: {schema}")
    described = [schema["description"]] if "description" in schema else []
    if "enum" in schema:
        described.append("One of: " + ", ".join(str(v) for v in schema["enum"]))
    properties = schema.get("properties", {})
    return agentcore.SchemaDefinition(
        type=getattr(agentcore.SchemaDefinitionType, schema["type"].upper()),
        description=". ".join(described) or None,
        items=definition(schema["items"]) if "items" in schema else None,
        properties={name: definition(p) for name, p in properties.items()} or None,
        required=schema.get("required") or None,
    )


def arguments_of(function: Callable[..., Any]) -> dict[str, Any]:
    """The JSON schema of a function's arguments, as pydantic checks them."""
    # pydantic takes a function as well as a type, which ty can't see.
    return TypeAdapter(function).json_schema()  # ty: ignore[invalid-type-form]


def tool_definition(
    name: str, function: Callable[..., Any]
) -> agentcore.ToolDefinition:
    """A tool named as its function, described by its docstring's first line."""
    summary = (function.__doc__ or name).strip().splitlines()[0]
    return agentcore.ToolDefinition(
        name=name,
        description=summary,
        input_schema=definition(arguments_of(function)),
    )


def tool_schema(tools: dict[str, Callable[..., Any]]) -> agentcore.ToolSchema:
    """A target's tools, inline."""
    return agentcore.ToolSchema.from_inline(
        [tool_definition(name, function) for name, function in tools.items()]
    )


def context_schema() -> agentcore.ToolSchema:
    """The seven lookups."""
    return tool_schema(LOOKUPS)


def memory_schema() -> agentcore.ToolSchema:
    """Memory's search."""
    return tool_schema(MemoryTarget().tools())


def resolved(schema: dict[str, Any], components: dict[str, Any]) -> dict[str, Any]:
    """A schema with each `$ref` to a component put in its place."""
    if "$ref" in schema:
        name = schema["$ref"].rpartition("/")[2]
        rest = {key: value for key, value in schema.items() if key != "$ref"}
        return resolved({**components[name], **rest}, components)
    found = dict(schema)
    if "items" in found:
        found["items"] = resolved(found["items"], components)
    if "properties" in found:
        found["properties"] = {
            name: resolved(each, components)
            for name, each in found["properties"].items()
        }
    return found


def operation_inputs(
    operation: dict[str, Any], components: dict[str, Any]
) -> dict[str, Any]:
    """An operation's path parameters and its body's fields side by side, as the
    worker sends them."""
    parameters = operation.get("parameters", [])
    properties = {each["name"]: each["schema"] for each in parameters}
    required = [each["name"] for each in parameters if each.get("required")]
    body = operation.get("requestBody", {}).get("content", {})
    if body:
        fields = resolved(body["application/json"]["schema"], components)
        properties |= fields["properties"]
        required += fields.get("required", [])
    return {"type": "object", "properties": properties, "required": required}


def app_schema() -> agentcore.ToolSchema:
    """The app's six operations, from its own routes and request models."""
    document = gateway_openapi(make_app())
    components = document["components"]["schemas"]
    return agentcore.ToolSchema.from_inline(
        [
            agentcore.ToolDefinition(
                name=operation["operationId"],
                description=operation["description"].splitlines()[0],
                input_schema=definition(operation_inputs(operation, components)),
            )
            for methods in document["paths"].values()
            for operation in methods.values()
        ]
    )
