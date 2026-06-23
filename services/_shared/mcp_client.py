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
            structured = getattr(result, "structuredContent", None)
            if structured is not None:
                return _unwrap(structured)
            texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
            return _unwrap(json.loads(texts[0])) if texts else None


def _unwrap(value):
    # FastMCP wraps non-object tool returns (e.g. list[dict]) under a single
    # "result" key to satisfy the JSON-Schema output contract. Object returns
    # (a plain dict) are passed through unwrapped, so peel only that wrapper.
    if isinstance(value, dict) and list(value.keys()) == ["result"]:
        return value["result"]
    return value
