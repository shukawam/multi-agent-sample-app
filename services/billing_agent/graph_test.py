from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.billing_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_billing_grounds_answer_and_emits_agent_span(span_exporter):
    mcp = _FakeMcp([{"account_id": "acct-001", "invoice_id": "inv-1002",
                     "amount": 49.0, "status": "overdue"}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Invoice inv-1002 is overdue."),
                            model="claude-test")
    answer = await handler("is my invoice paid for acct-001?")
    assert "inv-1002" in answer
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent billing-agent" in names
    assert "chat claude-test" in names
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent billing-agent")
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "billing-agent"
