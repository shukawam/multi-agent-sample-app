from mcp_servers.billing_mcp.server import search_invoices


def test_search_invoices_finds_by_account():
    results = search_invoices("invoice for acct-001")
    assert any(r["account_id"] == "acct-001" for r in results)


def test_search_invoices_empty_on_no_match():
    assert search_invoices("zzz-nonexistent") == []
