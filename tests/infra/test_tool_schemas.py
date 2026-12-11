"""The Lambda targets' tool schemas, made from the functions' signatures."""

from aws_cdk import aws_bedrockagentcore as agentcore
from tool_schemas import context_schema, memory_schema

STRING = agentcore.SchemaDefinitionType.STRING.value
INTEGER = agentcore.SchemaDefinitionType.INTEGER.value


def by_name(schema: agentcore.ToolSchema) -> dict[str, agentcore.ToolDefinition]:
    tools = schema.inline_schema or []
    return {tool.name: tool for tool in tools}


def test_the_context_target_has_the_seven_lookups():
    assert set(by_name(context_schema())) == {
        "lookup_term",
        "describe_fields",
        "get_plan",
        "get_claim_rules",
        "search_reference_data",
        "search_documents",
        "read_section",
    }


def test_a_lookups_inputs_come_from_its_signature():
    tool = by_name(context_schema())["read_section"]
    inputs = tool.input_schema
    properties = inputs.properties or {}

    assert tool.description.startswith("Read one numbered section")
    assert inputs.required == ["document", "number"]
    assert properties["document"].type.value == STRING
    assert properties["document"].description == (
        "One of: policy_wording, claims_manual"
    )
    assert properties["number"].type.value == INTEGER


def test_a_lookup_with_no_inputs_has_none():
    inputs = by_name(context_schema())["get_claim_rules"].input_schema

    assert inputs.properties is None
    assert inputs.required is None


def test_the_memory_target_has_its_search_with_the_ids_the_harness_fills():
    tools = by_name(memory_schema())

    assert set(tools) == {"search_memory"}
    inputs = tools["search_memory"].input_schema
    assert inputs.required == ["customer_id", "claim_id", "query"]
    assert all(p.type.value == STRING for p in (inputs.properties or {}).values())
