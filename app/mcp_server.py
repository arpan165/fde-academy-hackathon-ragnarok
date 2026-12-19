"""LaneSure Model Context Protocol server.

Run locally with:
    python -m app.mcp_server

The server exposes the existing LaneSure pipeline as an MCP tool. Authorization
and redaction remain in the backend pipeline; this module is only a protocol
adapter for MCP clients.
"""
from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from app.core.auth import UnknownRole, build_context
from app.core.pipeline import answer


mcp = MCPServer("LaneSure Claims Assistant")


@mcp.tool()
def ask_lanesure(
    question: str,
    user_id: str,
    role: str,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    """Answer a LaneSure policy or claim question for an authenticated user.

    Valid roles are customer, claims_executive, and claims_manager. The same
    ownership, authorization, refusal, and redaction rules as POST /ask apply.
    """
    try:
        context = build_context(user_id, role)
    except UnknownRole:
        return {
            "answer": "I can only help with policies and claims linked to your account.",
            "value": None,
            "sources": [],
            "refused": True,
        }
    return answer(question, context, conversation_id)


@mcp.tool()
def lanesure_health() -> dict[str, bool]:
    """Report whether the LaneSure MCP server is running."""
    return {"ok": True}


if __name__ == "__main__":
    mcp.run(transport="stdio")
