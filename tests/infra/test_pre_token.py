"""The pre-token trigger: an attempt's claim and customer go into its token."""

from typing import Any

from pre_token import handler


def event(metadata: dict[str, str] | None) -> dict[str, Any]:
    """A V3_0 client-credentials event, as Cognito sends it."""
    return {
        "version": "3",
        "triggerSource": "TokenGeneration_ClientCredentials",
        "region": "us-east-1",
        "userPoolId": "us-east-1_EXAMPLE",
        "userName": "ClientCredentials",
        "callerContext": {"clientId": "1example23456789"},
        "request": {
            "userAttributes": {},
            "groupConfiguration": None,
            "scopes": ["insureco/agent"],
            "clientMetadata": metadata,
        },
        "response": {"claimsAndScopeOverrideDetails": None},
    }


def added(answer: dict[str, Any]) -> dict[str, Any]:
    details = answer["response"]["claimsAndScopeOverrideDetails"]
    return details["accessTokenGeneration"]["claimsToAddOrOverride"]


def test_the_claim_and_customer_go_into_the_access_token():
    metadata = {"claim_id": "CLM-1001", "customer_id": "CUS-3001", "other": "x"}

    assert added(handler(event(metadata), None)) == {
        "claim_id": "CLM-1001",
        "customer_id": "CUS-3001",
    }


def test_a_token_asked_for_without_metadata_gets_no_claims():
    assert added(handler(event(None), None)) == {}
    assert added(handler(event({}), None)) == {}


def test_an_empty_id_is_left_out():
    metadata = {"claim_id": "CLM-1001", "customer_id": ""}

    assert added(handler(event(metadata), None)) == {"claim_id": "CLM-1001"}
