from services._shared.llm import FakeLLMClient
from services.returns_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


class _FakeEscalation:
    def __init__(self): self.asked = []
    async def ask(self, text):
        self.asked.append(text)
        return "Escalated. Ticket TKT-1 created."


async def test_returns_answers_when_order_found(span_exporter):
    mcp = _FakeMcp([{"order_id": "ord-100", "item": "Widget Pro", "status": "delivered"}])
    esc = _FakeEscalation()
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Your return is approved."),
                            model="claude-test", escalation=esc)
    answer = await handler("I want to return ord-100")
    assert "approved" in answer.lower()
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent returns-agent" in names
    assert "chat claude-test" in names
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent returns-agent")
    assert "support.escalated" not in agent_span.attributes
    assert esc.asked == []
    chat_span = next(s for s in span_exporter.get_finished_spans() if s.name.startswith("chat "))
    assert chat_span.parent is not None and chat_span.parent.span_id == agent_span.context.span_id


async def test_returns_escalates_when_order_not_found(span_exporter):
    esc = _FakeEscalation()
    handler = build_handler(mcp=_FakeMcp([]), llm=FakeLLMClient(reply="should not be used"),
                            model="claude-test", escalation=esc)
    answer = await handler("refund for ord-does-not-exist")
    assert answer == "Escalated. Ticket TKT-1 created."
    assert esc.asked == ["refund for ord-does-not-exist"]
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent returns-agent")
    assert agent_span.attributes["support.escalated"] is True
