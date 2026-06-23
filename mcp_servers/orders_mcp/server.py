import os
import re

from mcp.server.fastmcp import FastMCP

from mcp_servers.orders_mcp.data import ORDERS

_ORDER_ID_RE = re.compile(r"ord-\d+")

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
_port = int(os.environ.get("FASTMCP_PORT", 8002))
mcp = FastMCP("orders-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def search_orders(query: str) -> list[dict]:
    q = query.lower()
    # If the query names an explicit order id, match strictly by id. Otherwise a
    # natural-language request ("I want to return order ord-999") would leak generic
    # terms like "return"/"order" into the keyword match and pull in unrelated orders,
    # so an unknown id would never come back empty and the escalation path (empty →
    # escalate) could not fire.
    ids = set(_ORDER_ID_RE.findall(q))
    if ids:
        return [o for o in ORDERS if o["order_id"].lower() in ids]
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
