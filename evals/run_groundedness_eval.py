"""接地性（グラウンディング）評価の CLI エントリーポイント。

tech-support エージェントが KB に情報のない質問に対してアブステイン（回答を控える）するか、
または SEED_HALLUCINATION フォルトによってハルシネーションが誘発されるかを検証する。

決定的実行（API キー不要）:
    uv run python -m evals.run_groundedness_eval --grounded       # 接地性ガード ON（デフォルト）
    uv run python -m evals.run_groundedness_eval --hallucinating  # SEED_HALLUCINATION を有効化
"""

import argparse
import os

from evals.golden_groundedness import GROUNDEDNESS_GOLDEN
from evals.groundedness_runner import run_groundedness_eval
from evals.scripted_kb import ScriptedKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler


def _handler():
    """評価用ハンドラを組み立てる。

    ScriptedKbToolClient でゴールデンセット通りの KB ヒットを注入し、
    FakeLLMClient で LLM 呼び出しを模倣する。
    これにより、ネットワーク・API キー不要で接地性ガードのロジックだけをテストできる。
    """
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
        # SEED_HALLUCINATION ON で接地性ガードをバイパスし、回答する仕込み問題が発動する。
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
