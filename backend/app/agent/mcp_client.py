"""Authenticated MCP client for the agent.

The agent talks to Twiggy's own ``/mcp`` endpoint over the Streamable HTTP
transport using the official MCP Python SDK — exactly like a third-party
assistant would. The Bearer token is the *current user's* token, so every
tool call is authorized as that user by the existing auth middleware.

Failures are translated into ``AgentError`` with stable codes
(``mcp_unauthorized`` / ``mcp_unavailable`` / ``mcp_timeout``); messages never
contain the token, URLs with credentials, or SDK internals.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from app.agent.errors import AgentError
from app.agent.tool_adapter import MCPToolInfo

logger = logging.getLogger(__name__)

# Safety valve for list_tools pagination (10 tools today; this bounds a
# misbehaving server).
_MAX_TOOL_PAGES = 8


def _map_client_error(exc: BaseException) -> AgentError:
    """Classify an MCP client/transport failure. Never leaks internals."""
    # Import lazily: only needed on the failure path.
    try:
        from mcp.client.oauth._errors import AuthorizationRequiredError
    except ImportError:  # pragma: no cover - SDK layout change
        AuthorizationRequiredError = ()  # type: ignore[assignment]

    if AuthorizationRequiredError and isinstance(exc, AuthorizationRequiredError):
        logger.warning("MCP rejected the supplied token")
        return AgentError(
            401, "mcp_unauthorized", "the MCP server rejected the session token"
        )
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        logger.warning("MCP request timed out")
        return AgentError(504, "mcp_timeout", "the commerce tool service timed out")
    logger.warning("MCP call failed: %s", type(exc).__name__)
    return AgentError(
        502, "mcp_unavailable", "the commerce tool service is unavailable"
    )


class McpAgentClient:
    """One authenticated connection to ``/mcp`` for the length of a turn.

    Usage::

        async with McpAgentClient(url, token) as client:
            tools = await client.list_tools()
            result = await client.call_tool("view_cart", {})
    """

    def __init__(self, url: str, token: str, *, timeout: float = 30.0) -> None:
        self._url = url
        self._token = token
        self._timeout = timeout
        self._client: Any = None

    async def __aenter__(self) -> "McpAgentClient":
        from mcp import Client
        from mcp.client.oauth._bearer import BearerAuth

        try:
            self._client = Client(self._url, auth=BearerAuth(self._token))
            await self._client.__aenter__()
        except Exception as exc:
            self._client = None
            raise _map_client_error(exc) from exc
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        client, self._client = self._client, None
        if client is not None:
            try:
                await client.__aexit__(*exc_info)
            except Exception:  # pragma: no cover - teardown best effort
                logger.debug("MCP client teardown failed", exc_info=True)

    async def list_tools(self) -> list[MCPToolInfo]:
        """Discover the live tool set (paginated, bounded)."""
        tools: list[MCPToolInfo] = []
        cursor: str | None = None
        for _ in range(_MAX_TOOL_PAGES):
            try:
                page = await asyncio.wait_for(
                    self._require().list_tools(cursor=cursor),
                    timeout=self._timeout,
                )
            except Exception as exc:
                raise _map_client_error(exc) from exc
            for tool in page.tools:
                # The SDK models expose ``input_schema`` (the wire alias is
                # ``inputSchema``); accept either shape defensively.
                schema = getattr(tool, "input_schema", None)
                if schema is None:
                    schema = getattr(tool, "inputSchema", None)
                tools.append(
                    MCPToolInfo(
                        name=tool.name,
                        description=tool.description or "",
                        input_schema=dict(schema or {}),
                    )
                )
            cursor = getattr(page, "next_cursor", None)
            if not cursor:
                break
        return tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Execute one tool. Business failures come back as ``is_error``
        results (not exceptions); transport/auth failures raise AgentError."""
        try:
            return await asyncio.wait_for(
                self._require().call_tool(name, arguments),
                timeout=self._timeout,
            )
        except Exception as exc:
            raise _map_client_error(exc) from exc

    def _require(self) -> Any:
        if self._client is None:
            raise AgentError(502, "mcp_unavailable", "MCP client is not connected")
        return self._client


@asynccontextmanager
async def connect(url: str, token: str, *, timeout: float = 30.0) -> AsyncIterator[McpAgentClient]:
    client = McpAgentClient(url, token, timeout=timeout)
    async with client:
        yield client
