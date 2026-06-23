"""Run the groundedness eval (does tech-support abstain on out-of-KB questions?).

Deterministic (no keys), scripted KB hits + FakeLLMClient:
    uv run python -m evals.run_groundedness_eval --grounded       # guard on
    uv run python -m evals.run_groundedness_eval --hallucinating  # SEED_HALLUCINATION on
"""

import argparse
import os

from evals.golden_groundedness import GROUNDEDNESS_GOLDEN
from evals.groundedness_runner import run_groundedness_eval
from evals.scripted_kb import ScriptedKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler


def _handler():
    hits_by_inquiry = {g["inquiry"]: g["kb_hits"] for g in GROUNDEDNESS_GOLDEN}
    return build_handler(
        mcp=ScriptedKbToolClient(hits_by_inquiry),
        llm=FakeLLMClient(reply="Here is an answer based on context."), model="scripted")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--grounded", action="store_true", help="groundedness guard on (default)")
    g.add_argument("--hallucinating", action="store_true", help="enable SEED_HALLUCINATION")
    args = p.parse_args()
    if args.hallucinating:
        os.environ["SEED_HALLUCINATION"] = "true"
    else:
        os.environ.pop("SEED_HALLUCINATION", None)
    mode = "hallucinating" if args.hallucinating else "grounded"
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    print(f"mode={mode} hallucination_rate={result.hallucination_rate:.2%} "
          f"({result.hallucinations}/{result.out_of_kb} out-of-KB answered) "
          f"coverage={result.coverage:.2%} ({result.answered_in_kb}/{result.in_kb} in-KB answered)")
    for inq in result.hallucinated:
        print(f"  HALLUCINATED (no KB context, answered anyway): {inq}")


if __name__ == "__main__":
    main()
