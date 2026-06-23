"""billing-agent の ASGI アプリケーション組み立て。

環境変数から MCP URL・LLM 設定・サービス URL を読み込み、
graph.py のハンドラと _shared の A2A フレームワークを組み合わせて
Starlette ベースの ASGI アプリを返す。

FastAPI/Starlette に対して A2A の JSON-RPC エンドポイントと
Agent Card エンドポイント（/.well-known/agent.json）を追加するのは
`build_agent_app` が担当する。

依存:
  - services/_shared/a2a_app.py    … A2A エンドポイントを登録する共通ファクトリ
  - services/_shared/llm.py        … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py … MCP streamable-http クライアント
  - services/billing_agent/graph.py … ハンドラ本体
"""

import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.billing_agent.graph import build_handler


def create_app():
    """billing-agent ASGI アプリを構築して返す。

    main.py の uvicorn.run() に渡すだけでよい設計になっている。
    テスト時は create_app() を呼んで ASGI テストクライアントに渡せる。

    必須環境変数:
      - BILLING_MCP_URL: billing MCP サーバのベース URL（デフォルトなし。未設定で起動エラー）

    任意環境変数:
      - LLM_MODEL:     使用モデル（デフォルト: "claude-sonnet-4-6"）
      - BILLING_URL:   この Agent の公開 URL（Agent Card に記載。デフォルト: localhost:9003）

    Returns:
        Starlette アプリケーションインスタンス。
    """
    # BILLING_MCP_URL は必須。未設定なら KeyError で即クラッシュさせ、
    # 設定ミスを起動時に検出できるようにしている。
    mcp = McpToolClient(os.environ["BILLING_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"))
    # build_agent_app が A2A の JSON-RPC ルートと Agent Card エンドポイントを
    # Starlette アプリに追加する。name/description/url は Agent Card に使われ、
    # triage-agent が Agent Card を取得してどのエージェントに委譲するかを判断する。
    return build_agent_app(
        name="billing-agent", description="Answers billing and invoice questions.",
        url=os.getenv("BILLING_URL", "http://localhost:9003"), handler=handler)
