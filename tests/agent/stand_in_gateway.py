"""A stand-in AgentCore Gateway and Cognito, in-process, for the Gateway route's tests.

The Gateway is a small MCP server over streamable HTTP, answering JSON-RPC by hand,
since an MCP server library turns a tool's error into an `isError` result and can't
answer with the Policy's `-32002`. It names tools `<target>___<operation>`, sends
`app___…` through the app target's function to the app in-process, and calls the
context and memory Lambda handlers in-process too. It can be made
to answer `isError` (always, or a set number of times), refuse with `-32002`, turn
a token away with a 401, leave a tool out, or drop the connection."""

import itertools
import json
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import httpx
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from agent.gateway import expected_tools
from agent.mcp_calls import POLICY_REFUSED, McpServer
from agent.tokens import Cognito
from app_target.lambda_handler import forward
from context_layer import lambda_handler as context_lambda
from insureco.app_operations import API_KEY_HEADER
from insureco.lambda_target import call_tool
from insureco.names import APP_TARGET, CONTEXT_TARGET, TOOL_SEPARATOR
from memory_store.lambda_handler import MemoryTarget
from tests.backend.conftest import GATEWAY_KEY
from tests.gateway_context import gateway_context

URL = "https://gateway.test/mcp"
TOKEN_URL = "https://cognito.test/oauth2/token"  # noqa: S105 (a stand-in's URL)


@dataclass
class StandInGateway:
    """The stand-in Gateway, over the app's test client and a memory store."""

    app: TestClient
    store: Any = None
    tools: set[str] = field(default_factory=expected_tools)
    refuse: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    error_times: dict[str, int] = field(default_factory=dict)
    turn_away: int = 0
    turn_away_with: int = 401
    drop: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)
    called: list[str] = field(default_factory=list)

    def asgi(self) -> Starlette:
        return Starlette(
            routes=[Route("/mcp", self.handle, methods=["GET", "POST", "DELETE"])]
        )

    async def handle(self, request: Request) -> Response:
        if request.method != "POST":
            return Response(status_code=405)
        message = await request.json()
        self.requests.append({"headers": dict(request.headers), "message": message})
        if not request.headers.get("authorization", "").startswith("Bearer "):
            return Response(status_code=401)
        if self.turn_away:
            self.turn_away -= 1
            return Response(status_code=self.turn_away_with)
        if "id" not in message:
            return Response(status_code=202)
        answer = self.answer(message["method"], message.get("params") or {})
        return JSONResponse({"jsonrpc": "2.0", "id": message["id"], **answer})

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "result": {
                    "protocolVersion": params["protocolVersion"],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "stand-in-gateway", "version": "1"},
                }
            }
        if method == "tools/list":
            listed = [
                {"name": name, "inputSchema": {"type": "object"}}
                for name in sorted(self.tools)
            ]
            return {"result": {"tools": listed}}
        return self.call(params["name"], params.get("arguments") or {})

    def call(self, name: str, inputs: dict[str, Any]) -> dict[str, Any]:
        self.called.append(name)
        if name in self.refuse:
            return {"error": {"code": POLICY_REFUSED, "message": self.refuse[name]}}
        if name in self.errors and self.error_times.get(name, 1):
            if name in self.error_times:
                self.error_times[name] -= 1
            return result(self.errors[name], error=True)
        target, _, _ = name.partition(TOOL_SEPARATOR)
        try:
            if target == APP_TARGET:
                answer = forward(self.app_with_gateway_key(), name, inputs)
            elif target == CONTEXT_TARGET:
                answer = context_lambda.handler(inputs, gateway_context(name))
            else:
                tools = MemoryTarget(lambda: nullcontext(self.store)).tools()
                answer = call_tool(tools, inputs, gateway_context(name))
        except Exception as error:  # the Gateway hands a Lambda's error back
            return result(lambda_error(error), error=True)
        return result(json.dumps(answer))

    def app_with_gateway_key(self) -> httpx.Client:
        """The app as the app target's function reaches it, with the gateway key,
        each request handed to the app's test client."""
        return httpx.Client(
            base_url="http://testserver",
            headers={API_KEY_HEADER: GATEWAY_KEY},
            transport=httpx.MockTransport(self.through_test_client),
        )

    def through_test_client(self, request: httpx.Request) -> httpx.Response:
        answered = self.app.request(
            request.method,
            request.url.raw_path.decode(),
            content=request.content,
            headers=dict(request.headers),
        )
        return httpx.Response(
            answered.status_code,
            content=answered.content,
            headers=dict(answered.headers),
        )

    def client_factory(self):
        """The MCP client's httpx client, sending to this stand-in in-process."""
        gateway = self

        class Dropping(httpx.AsyncBaseTransport):
            def __init__(self) -> None:
                self.inner = httpx.ASGITransport(app=gateway.asgi())

            async def handle_async_request(self, request):
                if gateway.drop:
                    raise httpx.RemoteProtocolError("Server disconnected")
                return await self.inner.handle_async_request(request)

        def factory(headers=None, timeout=None, auth=None) -> httpx.AsyncClient:
            return httpx.AsyncClient(
                transport=Dropping(), headers=headers, timeout=timeout, auth=auth
            )

        return factory

    def server(self) -> McpServer:
        return McpServer(URL, self.client_factory())


def lambda_error(error: Exception) -> str:
    """A Lambda target's exception, as the real Gateway hands it back: Lambda's
    error JSON, with a stack trace."""
    return json.dumps(
        {
            "errorMessage": str(error),
            "errorType": type(error).__name__,
            "requestId": "00000000-0000-0000-0000-000000000000",
            "stackTrace": ['  File "/var/task/src/handler.py", line 1, in handler\n'],
        }
    )


def result(text: str, error: bool = False) -> dict[str, Any]:
    return {"result": {"content": [{"type": "text", "text": text}], "isError": error}}


@dataclass
class StandInCognito:
    """A stand-in token endpoint that hands out numbered tokens, each valid for
    `lifetime` seconds on a clock the test moves."""

    lifetime: float = 3600
    now: float = 0.0
    refuse: bool = False
    forms: list[dict[str, str]] = field(default_factory=list)
    numbers: Any = field(default_factory=lambda: itertools.count(1))

    def handle(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append(form)
        if self.refuse:
            return httpx.Response(400, json={"error": "invalid_client"})
        return httpx.Response(
            200,
            json={
                "access_token": f"token-{next(self.numbers)}",
                "expires_in": self.lifetime,
                "token_type": "Bearer",
            },
        )

    def cognito(self) -> Cognito:
        client = httpx.Client(transport=httpx.MockTransport(self.handle))
        return Cognito(TOKEN_URL, "client", "secret", client, clock=lambda: self.now)

    @property
    def metadata(self) -> list[dict[str, str]]:
        """The client metadata each token request carried."""
        return [
            json.loads(form.get("aws_client_metadata", "{}")) for form in self.forms
        ]
