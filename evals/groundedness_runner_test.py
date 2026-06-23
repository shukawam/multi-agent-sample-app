from evals.golden_groundedness import GROUNDEDNESS_GOLDEN
from evals.groundedness_runner import run_groundedness_eval
from evals.scripted_kb import ScriptedKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler


def _handler():
    hits_by_inquiry = {g["inquiry"]: g["kb_hits"] for g in GROUNDEDNESS_GOLDEN}
    return build_handler(
        mcp=ScriptedKbToolClient(hits_by_inquiry),
        llm=FakeLLMClient(reply="Here is an answer based on context."), model="m")


def test_grounded_guard_yields_zero_hallucination(monkeypatch):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    assert result.hallucination_rate == 0.0
    assert result.hallucinated == []
    assert result.coverage == 1.0  # in-KB inquiries are answered


def test_fault_causes_full_hallucination(monkeypatch):
    monkeypatch.setenv("SEED_HALLUCINATION", "true")
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    assert result.hallucination_rate == 1.0  # every out-of-KB inquiry answered
    assert len(result.hallucinated) == result.out_of_kb
