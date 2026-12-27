"""Remote MCP server (Phase 4): Streamable HTTP at ``/mcp``."""

from app.mcp.server import MCPGateway, build_mcp_app, mcp

__all__ = ["MCPGateway", "build_mcp_app", "mcp"]
