from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.tech_support_agent.graph import ABSTENTION_MESSAGE, build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_empty_kb_abstains_without_calling_llm(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    handler = build_handler(mcp=_FakeMcp([]),
                            llm=FakeLLMClient(reply="fabricated answer"), model="claude-test")

    answer = await handler("a question with no KB coverage")

    assert answer == ABSTENTION_MESSAGE
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert not any(n.startswith("chat ") for n in names)  # guard: no LLM call
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 0
    assert A.SUPPORT_FAULT not in agent_span.attributes


async def test_empty_kb_with_fault_hallucinates(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_HALLUCINATION", "true")
    handler = build_handler(mcp=_FakeMcp([]),
                            llm=FakeLLMClient(reply="fabricated answer"), model="claude-test")

    answer = await handler("a question with no KB coverage")

    assert answer == "fabricated answer"  # LLM was called despite no grounding
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert any(n.startswith("chat ") for n in names)
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_FAULT] == "hallucination"
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 0


async def test_handler_grounds_answer_and_emits_agent_span(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    mcp = _FakeMcp([{"id": "kb-1", "title": "Reset password", "text": "Go to settings."}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Go to settings to reset."),
                            model="claude-test")

    answer = await handler("how do I reset my password?")

    assert "settings" in answer.lower()
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert any(n == "invoke_agent tech-support-agent" for n in names)
    assert any(n == "chat claude-test" for n in names)
    agent_span = [s for s in span_exporter.get_finished_spans()
                  if s.name == "invoke_agent tech-support-agent"][0]
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "tech-support-agent"
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 1
    chat_span = next(s for s in span_exporter.get_finished_spans() if s.name.startswith("chat "))
    assert chat_span.parent is not None and chat_span.parent.span_id == agent_span.context.span_id


async def test_cost_bloat_marks_span_and_enlarges_prompt(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "10")
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)

    captured = {}

    class _CapturingLLM:
        async def chat(self, *, model, system, prompt):
            from services._shared.llm import LLMResponse
            captured["prompt"] = prompt
            return LLMResponse(text="ok", model=model, input_tokens=0,
                               output_tokens=0, finish_reason="stop")

    mcp = _FakeMcp([{"id": "kb-1", "title": "T", "text": "short context"}])
    handler = build_handler(mcp=mcp, llm=_CapturingLLM(), model="m")
    await handler("a grounded question")

    assert len(captured["prompt"]) > 10 * len("short context")
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_FAULT] == "cost_bloat"
