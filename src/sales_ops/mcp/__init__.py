"""MCP server exposing guarded tenant-scoped sales-ops tools."""

from sales_ops.mcp.server import create_mcp_server

__all__ = ["create_mcp_server"]
