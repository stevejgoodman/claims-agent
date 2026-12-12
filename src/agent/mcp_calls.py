"""MCP calls for the synchronous agent: listing a server's tools and calling one,
each over a session of its own on an event loop of its own, with the answer raw.
How a call fails is turned into the route's own errors here."""

import asyncio
from collections.abc import Coroutine, Iterator
from http import HTTPStatus
from typing import Any

import httpx
from langchain_mcp_adapters.sessions import (
    McpHttpClientFactory,
    StreamableHttpConnection,
    create_session,
)
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, PaginatedRequestParams

from agent.routes import GatewayFailed, GatewayRefused

TIMEOUT = 120
# The JSON-RPC error the Gateway answers with when its Policy refuses a call.
POLICY_REFUSED = -32002
UNAUTHORIZED = {HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN}


class Unauthorized(Exception):
    """The server turned the token away with a 401 or 403."""


def run_async[T](work: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine to the end on an event loop of its own, which never sets or
    clears the thread's loop, so no claim agent's thread takes another's."""
    with asyncio.Runner(loop_factory=asyncio.new_event_loop) as runner:
        return runner.run(work)


def leaves(error: BaseException) -> Iterator[BaseException]:
    """The errors an exception group holds, however deep, or the error itself."""
    if isinstance(error, BaseExceptionGroup):
        for inner in error.exceptions:
            yield from leaves(inner)
    else:
        yield error


def translated(error: Exception) -> Exception:
    """What a failed MCP call means to the route: a Policy refusal, a token turned
    away, or a Gateway that couldn't be reached or answered wrongly."""
    found = list(leaves(error))
    for leaf in found:
        if isinstance(leaf, McpError) and leaf.error.code == POLICY_REFUSED:
            return GatewayRefused(leaf.error.message)
    for leaf in found:
        if (
            isinstance(leaf, httpx.HTTPStatusError)
            and leaf.response.status_code in UNAUTHORIZED
        ):
            return Unauthorized(str(leaf))
    first = found[0]
    return GatewayFailed(f"The Gateway call failed: {str(first) or repr(first)}")


class McpServer:
    """One MCP server over streamable HTTP. Each request carries the headers it is
    given, such as the token and the trace's `traceparent`."""

    def __init__(
        self, url: str, client_factory: McpHttpClientFactory | None = None
    ) -> None:
        self.url = url
        self.client_factory = client_factory

    def connection(self, headers: dict[str, str]) -> StreamableHttpConnection:
        """A connection sending the headers."""
        connection = StreamableHttpConnection(
            transport="streamable_http", url=self.url, headers=headers, timeout=TIMEOUT
        )
        if self.client_factory is not None:
            connection["httpx_client_factory"] = self.client_factory
        return connection

    def tool_names(self, headers: dict[str, str]) -> set[str]:
        """The names of every tool the server lists."""
        return self.through(self.list_names(headers))

    def call(
        self, name: str, inputs: dict[str, Any], headers: dict[str, str]
    ) -> CallToolResult:
        """Call one tool and return its result as it came, `isError` and all."""
        return self.through(self.call_tool(name, inputs, headers))

    async def list_names(self, headers: dict[str, str]) -> set[str]:
        """List every tool, page by page, in a session of its own."""
        async with create_session(self.connection(headers)) as session:
            await session.initialize()
            names: set[str] = set()
            cursor = None
            while True:
                page = await session.list_tools(
                    params=PaginatedRequestParams(cursor=cursor)
                )
                names.update(tool.name for tool in page.tools)
                cursor = page.nextCursor
                if cursor is None:
                    return names

    async def call_tool(
        self, name: str, inputs: dict[str, Any], headers: dict[str, str]
    ) -> CallToolResult:
        """Call one tool in a session of its own."""
        async with create_session(self.connection(headers)) as session:
            await session.initialize()
            return await session.call_tool(name, inputs)

    def through[T](self, work: Coroutine[Any, Any, T]) -> T:
        """Run the work, turning how it failed into the route's errors."""
        try:
            return run_async(work)
        except Exception as error:
            raise translated(error) from error
