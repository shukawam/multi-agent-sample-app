from evals.latency_golden import LATENCY_GOLDEN
from evals.latency_runner import run_latency_eval
from evals.latent_kb import LatentKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 0.1


def _handler():
    return build_handler(mcp=LatentKbToolClient(),
                         llm=FakeLLMClient(reply="answer"), model="m")


def test_within_budget_when_no_latency(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET)
    assert result.breaches == 0
    assert result.max_s < _BUDGET


def test_breaches_budget_under_latency_spike(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.2")
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET)
    assert result.breaches == result.total
    assert result.max_s >= 0.2
    assert len(result.slow) == result.total
