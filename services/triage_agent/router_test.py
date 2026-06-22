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
