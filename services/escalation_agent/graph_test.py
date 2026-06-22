from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.escalation_agent.graph import build_handler


class _FakeMcp:
    def __init__(self): self.calls = []
    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return {"id": "TKT-7", "summary": arguments["summary"],
                "category": arguments.get("category", "general"), "status": "open"}


async def test_escalation_summarizes_and_creates_ticket(span_exporter):
    mcp = _FakeMcp()
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="cannot locate order ord-x"),
                            model="claude-test")

    reply = await handler("I returned ord-x weeks ago and got no refund")

    assert "TKT-7" in reply
    assert mcp.calls and mcp.calls[0][0] == "create_ticket"
    assert mcp.calls[0][1]["summary"] == "cannot locate order ord-x"
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent escalation-agent" in names
    assert "chat claude-test" in names
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent escalation-agent")
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "escalation-agent"
