"""triage エージェントの ASGI アプリ定義。

A2A プロトコル（JSON-RPC over HTTP）でリクエストを受け付け、
LLM で意図を分類して tech / billing / returns のいずれかの
下流エージェントへ委譲する。

依存:
- services/_shared/a2a_app.py: A2A サーバの共通ラッパ（Agent Card 公開を含む）。
- services/triage_agent/router.py: 分類・ルーティングロジック。
"""

import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import gateway_llm_from_env
from services.triage_agent.router import build_handler


def create_app():
    """triage エージェントの ASGI アプリを生成して返す。

    下流エージェント（tech / billing / returns）の URL を環境変数から読み込み、
    AgentClient でラップする。LLM クライアントは Kong AI Gateway を経由するよう
    gateway_llm_from_env() で初期化する。
    """
    # 下流エージェントのルートキー → AgentClient マップ。
    # キーは LLM の分類結果（"tech" / "billing" / "returns"）と一致させる必要がある。
    downstreams = {
        "tech": AgentClient(os.environ["TECH_SUPPORT_URL"]),
        "billing": AgentClient(os.environ["BILLING_URL"]),
        "returns": AgentClient(os.environ["RETURNS_URL"]),
    }
    handler = build_handler(
        llm=gateway_llm_from_env(),
        # TRIAGE_LLM_MODEL で分類モデルを切り替えられる。
        # 軽量モデル（gpt-4o-mini）で分類しコストを抑えるのがデフォルト設計。
        model=os.getenv("TRIAGE_LLM_MODEL", "gpt-4o-mini"),
        downstreams=downstreams)
    # build_agent_app は A2A の Agent Card エンドポイントとリクエストハンドラを
    # 1つの Starlette アプリにまとめて返す共通ヘルパ。
    return build_agent_app(
        name="triage-agent", description="Routes support requests to a specialist.",
        url=os.getenv("TRIAGE_URL", "http://localhost:9001"), handler=handler)
