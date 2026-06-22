import httpx

from services.frontend_api.app import create_app


class _FakeTriage:
    async def ask(self, text): return f"handled: {text}"


async def test_post_inquiry_returns_answer():
    app = create_app(triage=_FakeTriage())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        resp = await http.post("/inquiries", json={"text": "help"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "handled: help"}
