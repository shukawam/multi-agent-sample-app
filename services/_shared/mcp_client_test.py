import os
import socket
import subprocess
import time

import pytest

from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A


def _free_port():
    # TOCTOU window is acceptable for an integration test.
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture
def kb_server():
    port = _free_port()
    env = {**os.environ, "FASTMCP_PORT": str(port)}
    proc = subprocess.Popen(["uv", "run", "python", "-m", "mcp_servers.kb_mcp.server"], env=env)
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            sock = socket.create_connection(("127.0.0.1", port), 0.5)
            sock.close()
            break
        except OSError:
            time.sleep(0.2)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate()
    proc.wait(timeout=10)


async def test_call_tool_returns_results_and_emits_mcp_span(kb_server, span_exporter):
    client = McpToolClient(kb_server)
    result = await client.call_tool("search_knowledge_base", {"query": "password"})

    assert result  # non-empty hits
    span = [s for s in span_exporter.get_finished_spans() if s.name.startswith("execute_tool")][0]
    assert span.attributes[A.GEN_AI_TOOL_NAME] == "search_knowledge_base"
    assert span.attributes[A.MCP_METHOD_NAME] == "tools/call"
