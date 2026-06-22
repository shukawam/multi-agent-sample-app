import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.orders_mcp.data import ORDERS

_port = int(os.environ.get("FASTMCP_PORT", 8002))
mcp = FastMCP("orders-mcp", json_response=True, stateless_http=True, port=_port)


def search_orders(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for order in ORDERS:
        haystack = " ".join(
            [order["order_id"], order["item"], order["status"], *order["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(order)
    return hits


@mcp.tool()
def lookup_order(query: str) -> list[dict]:
    """Look up customer orders relevant to the query (order id, item, or status)."""
    return search_orders(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
