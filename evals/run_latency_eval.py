"""レイテンシ予算評価の CLI エントリーポイント。

SEED_MCP_LATENCY フォルトの ON/OFF でレイテンシ予算超過の有無を決定的に再現する。
ハンドラはプロセス内の LatentKbToolClient と FakeLLMClient で構成されるため、
ネットワーク・API キー不要で実行できる。

決定的実行（API キー不要）:
    uv run python -m evals.run_latency_eval --fast   # 仕込みレイテンシなし（デフォルト）
    uv run python -m evals.run_latency_eval --slow   # SEED_MCP_LATENCY を有効化
"""

import argparse
import os

from evals.latency_golden import LATENCY_GOLDEN
from evals.latency_runner import run_latency_eval
from evals.latent_kb import LatentKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler

# レイテンシ予算（秒）。--fast モードでは全件がこの予算内に収まることを期待する。
_BUDGET_S = 0.1
# デモ用の仕込みレイテンシ（秒）。予算 0.1s を確実に超えるよう 0.2s に設定している。
# ライブシステムのデフォルトは 2.0s だが、CI での待ち時間を減らすため小さくしている。
_DEMO_LATENCY_S = "0.2"   # small for a fast demo; the live default is 2.0s


def _handler():
    """評価用ハンドラを組み立てる。

    LatentKbToolClient を使うことで MCP サーバへのネットワーク呼び出しを省きつつ、
    SEED_MCP_LATENCY が有効なら KB ツール関数内の人工遅延をそのまま体験できる。
    """
    return build_handler(mcp=LatentKbToolClient(),
                         llm=FakeLLMClient(reply="answer based on context"), model="scripted")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--fast", action="store_true", help="no injected latency (default)")
    g.add_argument("--slow", action="store_true", help="enable SEED_MCP_LATENCY")
    args = p.parse_args()
    if args.slow:
        # SEED_MCP_LATENCY を有効にすると KB ツール関数内で MCP_LATENCY_SECONDS 秒の遅延が入る。
        # setdefault を使うことで、外部から MCP_LATENCY_SECONDS が設定済みの場合は上書きしない。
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
