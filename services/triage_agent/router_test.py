from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.triage_agent.router import build_classifier, build_handler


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


async def test_classifier_returns_matched_route(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    classify = build_classifier(
        llm=FakeLLMClient(reply="billing"), model="m",
        routes=["tech", "billing", "returns"])
    assert await classify("invoice question") == "billing"


async def test_classifier_unknown_falls_back_to_first(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    classify = build_classifier(
        llm=FakeLLMClient(reply="weather"), model="m", routes=["tech", "billing"])
    assert await classify("x") == "tech"


async def test_handler_marks_fault_span_when_misrouting_enabled(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_MISROUTING", "true")
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"), model="m",
        downstreams={"tech": _FakeAgent("ok")})
    await handler("anything")
    span = next(s for s in span_exporter.get_finished_spans()
                if s.name == "invoke_agent triage-agent")
    assert span.attributes[A.SUPPORT_FAULT] == "misrouting"


async def test_handler_no_fault_attr_when_disabled(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"), model="m",
        downstreams={"tech": _FakeAgent("ok")})
    await handler("anything")
    span = next(s for s in span_exporter.get_finished_spans()
                if s.name == "invoke_agent triage-agent")
    assert A.SUPPORT_FAULT not in span.attributes
