"""The Lambda targets' tool schemas: the context and memory targets' made from
the functions' signatures, and the app target's from the app's own routes."""

from aws_cdk import aws_bedrockagentcore as agentcore
from tool_schemas import app_schema, context_schema, memory_schema

STRING = agentcore.SchemaDefinitionType.STRING.value
INTEGER = agentcore.SchemaDefinitionType.INTEGER.value
NUMBER = agentcore.SchemaDefinitionType.NUMBER.value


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


# What the worker sends each app operation, beside the claim id.
WORKER_SENDS = {
    "get_claim": set(),
    "get_policy": set(),
    "get_claim_history": set(),
    "calculate_payout": {"benefit", "lines", "paid_by_others"},
    "record_decision": {"decision", "payout", "section", "reason", "decided_by"},
    "pay_claim": {"amount"},
}


def test_the_app_target_takes_what_the_worker_sends_each_operation():
    tools = by_name(app_schema())

    assert set(tools) == set(WORKER_SENDS)
    for name, sent in WORKER_SENDS.items():
        inputs = tools[name].input_schema
        assert set(inputs.properties or {}) == {"claim_id", *sent}, name
        assert set(inputs.required or []) == {"claim_id", *sent}, name
        assert tools[name].description


def test_the_app_targets_nested_inputs_are_spelled_out():
    inputs = by_name(app_schema())["calculate_payout"].input_schema
    properties = inputs.properties or {}
    line = properties["lines"].items

    assert (properties["benefit"].description or "").endswith("emergency_medical")
    assert line is not None
    assert line.properties
    assert properties["paid_by_others"].type.value == NUMBER
