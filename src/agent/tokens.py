"""Tokens for the Gateway: Cognito client-credentials tokens for the agent's client,
each asked for with the claim and customer it is for, which the pre-token trigger
copies into it (ADR 0002). Tokens are held in memory only, never checkpointed."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from agent import settings
from agent.routes import GatewayFailed
from insureco.names import agent_scope

TIMEOUT = 30
# A token with less than this left is renewed before a call.
RENEW_SECONDS = 5 * 60
METADATA = "aws_client_metadata"


@dataclass(frozen=True)
class Token:
    """An access token and when it expires, on the clock it was read by."""

    value: str
    expires_at: float


class Cognito:
    """The agent's Cognito client: its token endpoint, id and secret."""

    def __init__(
        self,
        token_url: str,
        client_id: str,
        client_secret: str,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.token_url = token_url
        self.credentials = (client_id, client_secret)
        self.client = client or httpx.Client(timeout=TIMEOUT)
        self.clock = clock

    def token(self, metadata: dict[str, str]) -> Token:
        """A fresh token, with the metadata for the pre-token trigger. Anything
        but a token back is a GatewayFailed."""
        form = {"grant_type": "client_credentials", "scope": agent_scope()}
        if metadata:
            form[METADATA] = json.dumps(metadata)
        try:
            response = self.client.post(
                self.token_url, data=form, auth=self.credentials
            )
        except httpx.TransportError as error:
            raise GatewayFailed(f"Cognito isn't answering: {error}") from error
        if response.is_error:
            raise GatewayFailed(
                f"Cognito refused a token ({response.status_code}): {response.text}"
            )
        try:
            answer = response.json()
            return Token(
                answer["access_token"], self.clock() + float(answer["expires_in"])
            )
        except (ValueError, KeyError, TypeError) as error:
            raise GatewayFailed("Cognito answered with no token") from error


def cognito_from_environment() -> Cognito:
    """The agent's Cognito client from COGNITO_TOKEN_URL, COGNITO_CLIENT_ID and
    COGNITO_CLIENT_SECRET, each required."""
    return Cognito(
        settings.required(settings.COGNITO_TOKEN_URL),
        settings.required(settings.COGNITO_CLIENT_ID),
        settings.required(settings.COGNITO_CLIENT_SECRET),
    )


class AttemptToken:
    """One attempt's token, asked for with its claim and customer, renewed when it
    is near expiry or when the Gateway turns it away."""

    def __init__(self, cognito: Cognito, metadata: dict[str, str]) -> None:
        self.cognito = cognito
        self.metadata = metadata
        self.current: Token | None = None

    def bearer(self) -> str:
        """The token to send now, renewed first when under 5 minutes are left."""
        current = self.current
        if current is None or current.expires_at - self.cognito.clock() < (
            RENEW_SECONDS
        ):
            return self.renew()
        return current.value

    def renew(self) -> str:
        """Get a fresh token and send that from now on."""
        self.current = self.cognito.token(self.metadata)
        return self.current.value
