from mcp_servers.kb_mcp.server import search_kb


def test_search_kb_finds_by_keyword():
    results = search_kb("password reset")
    assert any("password" in d["title"].lower() or "password" in d["text"].lower()
               for d in results)


def test_search_kb_returns_empty_on_no_match():
    assert search_kb("zzz-nonexistent-topic") == []


from mcp_servers.kb_mcp.server import _kb_tool


async def test_kb_tool_returns_hits_without_latency(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    results = await _kb_tool("password reset")
    assert any("password" in d["title"].lower() or "password" in d["text"].lower()
               for d in results)
