"""The six operations' OpenAPI document, and the API rules every `/agent` operation
keeps."""

from backend.api_rules import rule_breaks
from backend.gateway_openapi import gateway_openapi
from backend.main import app
from insureco.app_operations import OPERATIONS

SIX = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


def operations_in(document: dict) -> dict[str, dict]:
    return {
        operation["operationId"]: operation
        for methods in document["paths"].values()
        for operation in methods.values()
    }


def schema_of_body(document: dict, operation: dict) -> dict:
    body = operation["requestBody"]["content"]["application/json"]["schema"]
    return document["components"]["schemas"][body["$ref"].split("/")[-1]]


def test_the_file_holds_exactly_the_six_operations_and_keeps_the_rules():
    document = gateway_openapi(app)
    assert set(operations_in(document)) == set(OPERATIONS) == SIX
    assert rule_breaks(document) == []


def test_the_file_has_no_security_or_header_parameters():
    document = gateway_openapi(app)
    assert "securitySchemes" not in document["components"]
    for operation in operations_in(document).values():
        assert "security" not in operation
        assert all(p["in"] != "header" for p in operation.get("parameters", []))


def test_the_payment_body_requires_its_amount():
    document = gateway_openapi(app)
    pay_claim = operations_in(document)["pay_claim"]
    assert schema_of_body(document, pay_claim)["required"] == ["amount"]


def test_every_agent_operation_keeps_the_rules():
    agent_paths = {
        path: methods
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/agent/")
    }
    document = {**app.openapi(), "paths": agent_paths}
    assert rule_breaks(document) == []
    assert {"start_claim", "fail_claim", "record_model_call", "record_step"} <= set(
        operations_in(document)
    )


def test_the_document_names_no_server():
    assert "servers" not in gateway_openapi(app)
