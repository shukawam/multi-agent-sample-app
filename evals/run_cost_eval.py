"""トークン予算評価の CLI エントリーポイント。

SEED_COST_BLOAT フォルトの ON/OFF でプロンプト膨張によるトークン予算超過を決定的に再現する。
ネットワーク・API キー不要で、「改善前（膨張）→ 改善後（スリム）」の差を比較できる。

決定的実行（API キー不要）:
    uv run python -m evals.run_cost_eval --lean      # プロンプト膨張なし（デフォルト）
    uv run python -m evals.run_cost_eval --bloated   # SEED_COST_BLOAT を有効化
"""

import argparse
import os

from evals.cost_golden import COST_GOLDEN
from evals.cost_runner import run_cost_eval
from evals.scripted_kb import ScriptedKbToolClient
from evals.token_llm import RecordingTokenLLMClient
from services.tech_support_agent.graph import build_handler

# 入力トークン予算。これを超えるとコスト的に問題ありと判定する。
_BUDGET = 200
# 全問い合わせに共通の KB ヒット（1 件）。プロンプトに埋め込まれるコンテキスト量を統一する。
_ONE_HIT = [{"id": "kb-1", "title": "Doc", "text": "relevant context for the answer"}]


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--lean", action="store_true", help="no prompt bloat (default)")
    g.add_argument("--bloated", action="store_true", help="enable SEED_COST_BLOAT")
    args = p.parse_args()
    if args.bloated:
        # SEED_COST_BLOAT ON でプロンプト・コンテキストが意図的に膨張する仕込み問題が発動する。
        os.environ["SEED_COST_BLOAT"] = "true"
    else:
        os.environ.pop("SEED_COST_BLOAT", None)
    mode = "bloated" if args.bloated else "lean"
    # RecordingTokenLLMClient をハンドラと評価ランナーの両方に渡し、同じ log リストを共有させる。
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
