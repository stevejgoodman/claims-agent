"""The context layer as the Gateway's Lambda target."""

import pytest

from context_layer import files
from context_layer.files import Refused
from context_layer.lambda_handler import handler
from context_layer.tools import LOOKUPS
from insureco.lambda_target import ToolRefused
from tests.gateway_context import gateway_context
from tests.import_blocking import imports_without

INPUTS = {
    "lookup_term": {"term": "physician"},
    "describe_fields": {"record": "claim"},
    "get_plan": {"plan": "premium"},
    "get_claim_rules": {},
    "search_reference_data": {"query": "strike"},
    "search_documents": {"query": "baggage delay"},
    "read_section": {"document": "claims_manual", "number": 14},
}


def test_the_seven_lookups_are_the_tools():
    assert set(LOOKUPS) == set(INPUTS)


@pytest.mark.parametrize(("name", "inputs"), INPUTS.items())
def test_each_lookup_answers_as_it_does_in_process(name, inputs):
    answer = handler(dict(inputs), gateway_context(f"context___{name}"))

    assert answer == getattr(files, name)(**inputs).model_dump(mode="json")
    assert answer["sources"] or name == "search_reference_data"


def test_a_lookup_the_context_layer_refuses_raises_its_sentence():
    with pytest.raises(Refused, match='doesn\'t define "zeppelin"'):
        handler({"term": "zeppelin"}, gateway_context("context___lookup_term"))


def test_inputs_that_dont_fit_are_refused_plainly():
    inputs = {"document": "nope", "number": 1}

    with pytest.raises(ToolRefused) as refused:
        handler(inputs, gateway_context("context___read_section"))

    assert str(refused.value) == (
        "read_section can't take these inputs: document: "
        "Input should be 'policy_wording' or 'claims_manual'"
    )


def test_an_unknown_tool_is_refused():
    with pytest.raises(ToolRefused, match="no tool context___pay_claim"):
        handler({}, gateway_context("context___pay_claim"))


def test_the_handler_needs_only_the_context_zips_packages():
    blocked = ("agent", "backend", "memory_store", "langgraph", "langchain_core")

    assert imports_without("context_layer.lambda_handler", blocked) == ""
