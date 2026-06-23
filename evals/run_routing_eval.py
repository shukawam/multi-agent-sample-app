"""ルーティング正解率評価（eval）の CLI エントリーポイント。

「仕込み問題のある状態（confused）」と「正常状態（good）」を切り替えることで、
改善前後のルーティング精度の差を決定的に再現できる。

決定的実行（API キー不要）:
    uv run python -m evals.run_routing_eval --scripted good     # 正常: 全件正解
    uv run python -m evals.run_routing_eval --scripted confused # 仕込み: billing を tech に誤送
ライブ実行（Kong + プロバイダキーが必要、LLM_GATEWAY_URL / LLM_PROVIDER 環境変数を設定）:
    uv run python -m evals.run_routing_eval --live
"""

import argparse

from evals.golden_set import ROUTING_GOLDEN
from evals.runner import run_routing_eval
from evals.scripted_llm import ScriptedLLMClient
from services.triage_agent.router import build_classifier

# triage-agent が認識するルートキーの一覧。build_classifier に渡してシステムプロンプトを生成する。
_ROUTES = ["tech", "billing", "returns"]


def _build_classifier(mode: str):
    """指定モードに合わせた分類器を組み立てる。

    - "live": 実際のゲートウェイ LLM を使う（ネットワーク・キーが必要）。
    - "good": ゴールデンセットと同じ正解マッピングを返す ScriptedLLMClient を使う。
    - "confused": billing の問い合わせを意図的に tech に誤ルーティングする仕込み問題を再現する。

    Args:
        mode: "live" / "good" / "confused" のいずれか。

    Returns:
        `async def (inquiry: str) -> str` のシグネチャを持つ分類器 callable。
    """
    if mode == "live":
        import os

        from services._shared.llm import gateway_llm_from_env
        return build_classifier(
            llm=gateway_llm_from_env(),
            model=os.getenv("TRIAGE_LLM_MODEL", "gpt-4o-mini"), routes=_ROUTES)
    # ゴールデンセットから「正解」マッピングを構築する。
    good = {g["inquiry"]: g["expected_route"] for g in ROUTING_GOLDEN}
    if mode == "confused":
        # 仕込み問題: billing 問い合わせを tech に誤ルーティングするパターンを注入する。
        # 実際のシステムでは「billing エージェントへのルーティング精度が低下した」状態を模倣する。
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
