"""Cognito tokens for the Gateway: what happens when Cognito doesn't give one."""

import httpx
import pytest

from agent.routes import GatewayFailed
from agent.tokens import Cognito
from tests.agent.stand_in_gateway import TOKEN_URL


def cognito_answering(handle) -> Cognito:
    client = httpx.Client(transport=httpx.MockTransport(handle))
    return Cognito(TOKEN_URL, "client", "secret", client)


def test_cognito_not_answering_is_a_gateway_failure():
    def unreachable(request):
        raise httpx.ConnectError("no route to host")

    with pytest.raises(GatewayFailed, match="Cognito isn't answering"):
        cognito_answering(unreachable).token({})


def test_an_answer_with_no_token_is_a_gateway_failure():
    with pytest.raises(GatewayFailed, match="no token"):
        cognito_answering(lambda request: httpx.Response(200, json={})).token({})


def test_the_client_id_and_secret_are_sent_as_basic_auth():
    seen = []

    def answer(request):
        seen.append(request.headers["authorization"])
        return httpx.Response(200, json={"access_token": "t", "expires_in": 60})

    cognito_answering(answer).token({})
    assert seen == ["Basic " + "Y2xpZW50OnNlY3JldA=="]
