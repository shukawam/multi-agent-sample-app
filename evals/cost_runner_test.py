from evals.cost_golden import COST_GOLDEN
from evals.cost_runner import run_cost_eval
from evals.scripted_kb import ScriptedKbToolClient
from evals.token_llm import RecordingTokenLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 200
_ONE_HIT = [{"id": "kb-1", "title": "Doc", "text": "relevant context for the answer"}]


def _handler_and_log():
    llm = RecordingTokenLLMClient()
    kb = ScriptedKbToolClient({q: _ONE_HIT for q in COST_GOLDEN})
    handler = build_handler(mcp=kb, llm=llm, model="m")
    return handler, llm.input_tokens_log


def test_within_token_budget_when_lean(monkeypatch):
    monkeypatch.delenv("SEED_COST_BLOAT", raising=False)
    handler, log = _handler_and_log()
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=log)
    assert result.breaches == 0
    assert result.max_tokens < _BUDGET


def test_breaches_token_budget_when_bloated(monkeypatch):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "50")
    handler, log = _handler_and_log()
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=log)
    assert result.breaches == result.total
    assert len(result.expensive) == result.total
    assert result.max_tokens >= _BUDGET
