from services._shared.llm import FakeLLMClient
from services.triage_agent.router import build_handler


class _FakeAgent:
    def __init__(self, reply): self._reply = reply
    async def ask(self, text): return self._reply


async def test_triage_delegates_to_classified_route():
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"),  # classifier returns a route key
        model="claude-test",
        downstreams={"tech": _FakeAgent("resolved by tech support")})
    answer = await handler("my webhook returns 500")
    assert answer == "resolved by tech support"


async def test_triage_routes_to_each_downstream():
    agents = {k: _FakeAgent(f"handled by {k}") for k in ("tech", "billing", "returns")}
    for chosen in ("tech", "billing", "returns"):
        handler = build_handler(llm=FakeLLMClient(reply=chosen),
                                model="claude-test", downstreams=agents)
        assert await handler("some request") == f"handled by {chosen}"


async def test_triage_route_match_is_case_insensitive():
    agents = {"tech": _FakeAgent("T"), "billing": _FakeAgent("B")}
    handler = build_handler(llm=FakeLLMClient(reply="BILLING"),
                            model="claude-test", downstreams=agents)
    assert await handler("x") == "B"


async def test_triage_unknown_route_falls_back_to_first():
    agents = {"tech": _FakeAgent("T"), "billing": _FakeAgent("B")}
    handler = build_handler(llm=FakeLLMClient(reply="weather"),
                            model="claude-test", downstreams=agents)
    assert await handler("x") == "T"
