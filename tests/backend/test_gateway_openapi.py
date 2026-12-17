"""The Gateway's OpenAPI file, and the API rules every `/agent` operation keeps."""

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


def test_the_file_holds_exactly_the_six_operations_and_keeps_the_rules(client):
    document = client.get("/agent/openapi.json").json()
    assert set(operations_in(document)) == set(OPERATIONS) == SIX
    assert rule_breaks(document) == []


def test_the_file_has_no_security_or_header_parameters(client):
    document = client.get("/agent/openapi.json").json()
    assert "securitySchemes" not in document["components"]
    for operation in operations_in(document).values():
        assert "security" not in operation
        assert all(p["in"] != "header" for p in operation.get("parameters", []))


def test_the_file_is_served_at_the_requests_own_url(client):
    document = client.get("/agent/openapi.json").json()
    assert document["servers"] == [{"url": "http://testserver"}]


def test_the_server_url_is_an_argument():
    document = gateway_openapi(app, "https://app.example.com/")
    assert document["servers"] == [{"url": "https://app.example.com"}]


def test_the_payment_body_requires_its_amount(client):
    document = client.get("/agent/openapi.json").json()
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


def test_the_file_needs_the_key(client):
    response = client.get("/agent/openapi.json", headers={"X-API-Key": "wrong"})
    assert response.status_code == 401
    del client.headers["X-API-Key"]
    assert client.get("/agent/openapi.json").status_code == 401


def test_with_no_server_url_the_file_names_no_server():
    assert "servers" not in gateway_openapi(app)
