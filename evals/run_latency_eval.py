"""Run the latency-budget eval (does the request stay within the latency budget?).

Deterministic (no keys), in-process injected MCP latency + FakeLLMClient:
    uv run python -m evals.run_latency_eval --fast   # no injected latency
    uv run python -m evals.run_latency_eval --slow   # SEED_MCP_LATENCY on
"""

import argparse
import os

from evals.latency_golden import LATENCY_GOLDEN
from evals.latency_runner import run_latency_eval
from evals.latent_kb import LatentKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET_S = 0.1
_DEMO_LATENCY_S = "0.2"   # small for a fast demo; the live default is 2.0s


def _handler():
    return build_handler(mcp=LatentKbToolClient(),
                         llm=FakeLLMClient(reply="answer based on context"), model="scripted")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--fast", action="store_true", help="no injected latency (default)")
    g.add_argument("--slow", action="store_true", help="enable SEED_MCP_LATENCY")
    args = p.parse_args()
    if args.slow:
        os.environ["SEED_MCP_LATENCY"] = "true"
        os.environ.setdefault("MCP_LATENCY_SECONDS", _DEMO_LATENCY_S)
    else:
        os.environ.pop("SEED_MCP_LATENCY", None)
    mode = "slow" if args.slow else "fast"
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET_S)
    print(f"mode={mode} budget={result.budget_s:.3f}s p95={result.p95_s:.3f}s "
          f"max={result.max_s:.3f}s breaches={result.breaches}/{result.total}")
    for s in result.slow:
        print(f"  SLOW (> budget): {s['seconds']}s :: {s['inquiry']}")


if __name__ == "__main__":
    main()
