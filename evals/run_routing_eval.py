"""Run the routing-accuracy eval.

Deterministic (no keys):
    uv run python -m evals.run_routing_eval --scripted good
    uv run python -m evals.run_routing_eval --scripted confused
Live (needs Kong + provider keys, triage env LLM_GATEWAY_URL/LLM_PROVIDER):
    uv run python -m evals.run_routing_eval --live
"""

import argparse

from evals.golden_set import ROUTING_GOLDEN
from evals.runner import run_routing_eval
from evals.scripted_llm import ScriptedLLMClient
from services.triage_agent.router import build_classifier

_ROUTES = ["tech", "billing", "returns"]


def _build_classifier(mode: str):
    if mode == "live":
        import os

        from services._shared.llm import gateway_llm_from_env
        return build_classifier(
            llm=gateway_llm_from_env(),
            model=os.getenv("TRIAGE_LLM_MODEL", "gpt-4o-mini"), routes=_ROUTES)
    good = {g["inquiry"]: g["expected_route"] for g in ROUTING_GOLDEN}
    if mode == "confused":
        good = {k: ("tech" if v == "billing" else v) for k, v in good.items()}
    return build_classifier(llm=ScriptedLLMClient(good), model="scripted", routes=_ROUTES)


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--scripted", choices=["good", "confused"], default="good")
    g.add_argument("--live", action="store_true")
    args = p.parse_args()
    mode = "live" if args.live else args.scripted
    result = run_routing_eval(classifier=_build_classifier(mode), golden=ROUTING_GOLDEN)
    print(f"mode={mode} routing_accuracy={result.accuracy:.2%} "
          f"({result.correct}/{result.total})")
    for m in result.mismatches:
        print(f"  MISROUTED: expected={m['expected']} actual={m['actual']} :: {m['inquiry']}")


if __name__ == "__main__":
    main()
