"""Run the token-budget eval (does the request stay within the input-token budget?).

Deterministic (no keys), prompt-length token estimate + scripted KB:
    uv run python -m evals.run_cost_eval --lean      # no bloat
    uv run python -m evals.run_cost_eval --bloated    # SEED_COST_BLOAT on
"""

import argparse
import os

from evals.cost_golden import COST_GOLDEN
from evals.cost_runner import run_cost_eval
from evals.scripted_kb import ScriptedKbToolClient
from evals.token_llm import RecordingTokenLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 200
_ONE_HIT = [{"id": "kb-1", "title": "Doc", "text": "relevant context for the answer"}]


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--lean", action="store_true", help="no prompt bloat (default)")
    g.add_argument("--bloated", action="store_true", help="enable SEED_COST_BLOAT")
    args = p.parse_args()
    if args.bloated:
        os.environ["SEED_COST_BLOAT"] = "true"
    else:
        os.environ.pop("SEED_COST_BLOAT", None)
    mode = "bloated" if args.bloated else "lean"
    llm = RecordingTokenLLMClient()
    kb = ScriptedKbToolClient({q: _ONE_HIT for q in COST_GOLDEN})
    handler = build_handler(mcp=kb, llm=llm, model="scripted")
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=llm.input_tokens_log)
    print(f"mode={mode} token_budget={result.token_budget} p95={result.p95_tokens} "
          f"max={result.max_tokens} breaches={result.breaches}/{result.total}")
    for e in result.expensive:
        print(f"  OVER BUDGET: {e['tokens']} tokens :: {e['inquiry']}")


if __name__ == "__main__":
    main()
