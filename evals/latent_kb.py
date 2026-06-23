from mcp_servers.kb_mcp.server import _kb_tool


class LatentKbToolClient:
    """In-process kb tool client that runs the real injected latency + search.

    Matches McpToolClient.call_tool(name, arguments), so the tech-support handler
    incurs the same SEED_MCP_LATENCY delay the live MCP server would, with no network.
    """

    async def call_tool(self, name: str, arguments: dict) -> list:
        return await _kb_tool(arguments["query"])
