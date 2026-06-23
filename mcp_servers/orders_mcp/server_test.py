from mcp_servers.orders_mcp.server import search_orders


def test_search_orders_finds_by_id():
    results = search_orders("status of order ord-100")
    assert any(r["order_id"] == "ord-100" for r in results)


def test_search_orders_empty_when_unknown():
    assert search_orders("ord-999999") == []


def test_search_orders_unknown_id_in_natural_language_is_empty():
    # Generic words ("return", "order") must not match a known order's keywords
    # when the query names an unknown id — otherwise escalation never triggers.
    assert search_orders("I want to return order ord-999") == []


def test_search_orders_known_id_in_natural_language_matches_only_that_order():
    results = search_orders("I want to return order ord-100")
    assert [r["order_id"] for r in results] == ["ord-100"]
