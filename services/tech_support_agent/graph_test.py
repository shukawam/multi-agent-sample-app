from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.tech_support_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_handler_grounds_answer_and_emits_agent_span(span_exporter):
    mcp = _FakeMcp([{"id": "kb-1", "title": "Reset password", "text": "Go to settings."}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Go to settings to reset."),
                            model="claude-test")

    answer = await handler("how do I reset my password?")

    assert "settings" in answer.lower()
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert any(n == "invoke_agent tech-support-agent" for n in names)
    assert any(n == "chat claude-test" for n in names)  # LLM span nested under agent span
    agent_span = [s for s in span_exporter.get_finished_spans()
                  if s.name == "invoke_agent tech-support-agent"][0]
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "tech-support-agent"
