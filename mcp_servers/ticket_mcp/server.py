import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.ticket_mcp import data

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
_port = int(os.environ.get("FASTMCP_PORT", 8003))
mcp = FastMCP("ticket-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def create_ticket_record(summary: str, category: str = "general") -> dict:
    ticket = {
        "id": f"TKT-{len(data.TICKETS) + 1}",
        "summary": summary,
        "category": category,
        "status": "open",
    }
    data.TICKETS.append(ticket)
    return ticket


@mcp.tool()
def create_ticket(summary: str, category: str = "general") -> dict:
    """Create a support ticket for human follow-up and return the created ticket."""
    return create_ticket_record(summary, category)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
