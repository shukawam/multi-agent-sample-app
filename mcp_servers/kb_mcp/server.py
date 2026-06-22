from mcp.server.fastmcp import FastMCP
from mcp_servers.kb_mcp.data import KB_DOCS

mcp = FastMCP("kb-mcp", json_response=True, stateless_http=True)


def search_kb(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for doc in KB_DOCS:
        haystack = " ".join([doc["title"], doc["text"], *doc["keywords"]]).lower()
        if any(term in haystack for term in q.split()):
            hits.append(doc)
    return hits


@mcp.tool()
def search_knowledge_base(query: str) -> list[dict]:
    """Search the support knowledge base for articles relevant to the query."""
    return search_kb(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
