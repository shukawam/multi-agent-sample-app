from mcp_servers.ticket_mcp import data
from mcp_servers.ticket_mcp.server import create_ticket_record


def test_create_ticket_returns_id_and_records():
    data.TICKETS.clear()
    t = create_ticket_record("customer cannot find order", category="returns")
    assert t["id"] == "TKT-1"
    assert t["status"] == "open"
    assert t["category"] == "returns"
    assert len(data.TICKETS) == 1


def test_create_ticket_increments_id():
    data.TICKETS.clear()
    create_ticket_record("first")
    second = create_ticket_record("second")
    assert second["id"] == "TKT-2"
