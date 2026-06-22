import json

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("mcp-client")


class McpToolClient:
    def __init__(self, base_url: str):
        self._base_url = base_url

    async def call_tool(self, name: str, arguments: dict) -> list[dict] | dict | str | None:
        with _tracer.start_as_current_span(f"execute_tool {name}") as span:
            span.set_attribute(A.GEN_AI_OPERATION_NAME, "execute_tool")
            span.set_attribute(A.GEN_AI_TOOL_NAME, name)
            span.set_attribute(A.MCP_METHOD_NAME, "tools/call")
            async with streamable_http_client(self._base_url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
            # FastMCP returns structured content; prefer structuredContent, else text.
            if getattr(result, "structuredContent", None) is not None:
                return result.structuredContent
            texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
            return json.loads(texts[0]) if texts else None
