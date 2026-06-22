from mcp_servers.orders_mcp.server import search_orders


def test_search_orders_finds_by_id():
    results = search_orders("status of order ord-100")
    assert any(r["order_id"] == "ord-100" for r in results)


def test_search_orders_empty_when_unknown():
    assert search_orders("ord-999999") == []
