from evals.golden_set import ROUTING_GOLDEN
from evals.runner import run_routing_eval
from evals.scripted_llm import ScriptedLLMClient
from services.triage_agent.router import build_classifier

_ROUTES = ["tech", "billing", "returns"]


def _classifier_from_scripted(mapping):
    llm = ScriptedLLMClient(route_by_inquiry=mapping)
    return build_classifier(llm=llm, model="m", routes=_ROUTES)


def test_perfect_scripted_model_scores_full_accuracy(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    # a scripted "model" that always returns the expected route
    mapping = {g["inquiry"]: g["expected_route"] for g in ROUTING_GOLDEN}
    result = run_routing_eval(
        classifier=_classifier_from_scripted(mapping), golden=ROUTING_GOLDEN)
    assert result.total == len(ROUTING_GOLDEN)
    assert result.correct == result.total
    assert result.accuracy == 1.0
    assert result.mismatches == []


def test_confused_scripted_model_scores_lower(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    # a scripted model that mislabels every billing inquiry as tech
    mapping = {g["inquiry"]: ("tech" if g["expected_route"] == "billing"
                              else g["expected_route"]) for g in ROUTING_GOLDEN}
    result = run_routing_eval(
        classifier=_classifier_from_scripted(mapping), golden=ROUTING_GOLDEN)
    assert result.accuracy < 1.0
    assert any(m["expected"] == "billing" and m["actual"] == "tech"
               for m in result.mismatches)
