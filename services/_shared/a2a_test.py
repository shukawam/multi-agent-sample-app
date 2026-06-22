import httpx
import pytest

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient


@pytest.fixture
def echo_app():
    async def handler(text: str) -> str:
        return f"echo: {text}"
    return build_agent_app(
        name="echo-agent", description="echoes input",
        url="http://test", handler=handler)


async def test_agent_card_served(echo_app):
    transport = httpx.ASGITransport(app=echo_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        resp = await http.get("/.well-known/agent-card.json")
        assert resp.status_code == 200
        assert resp.json()["name"] == "echo-agent"


async def test_client_ask_round_trips(echo_app):
    transport = httpx.ASGITransport(app=echo_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        client = AgentClient("http://test", http_client=http)
        reply = await client.ask("hello")
        assert reply == "echo: hello"
