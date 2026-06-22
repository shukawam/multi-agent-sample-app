import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.billing_mcp.data import INVOICES

_port = int(os.environ.get("FASTMCP_PORT", 8001))
mcp = FastMCP("billing-mcp", json_response=True, stateless_http=True, port=_port)


def search_invoices(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for inv in INVOICES:
        haystack = " ".join(
            [inv["account_id"], inv["invoice_id"], inv["status"], *inv["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(inv)
    return hits


@mcp.tool()
def lookup_invoices(query: str) -> list[dict]:
    """Look up billing invoices relevant to the query (account id, invoice id, or status)."""
    return search_invoices(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
