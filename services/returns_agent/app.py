"""returns-agent の ASGI アプリケーション組み立て。

orders MCP・escalation-agent A2A クライアント・LLM を組み合わせて
A2A 対応の Starlette アプリを生成する。

returns-agent は triage-agent の下流エージェントであると同時に、
注文不明時は escalation-agent へ A2A 二次委譲を行う中間エージェントでもある。
そのため、他の専門エージェントと異なり `AgentClient`（escalation 用）も保持する。

依存:
  - services/_shared/a2a_app.py    … A2A エンドポイントを登録する共通ファクトリ
  - services/_shared/a2a_client.py … escalation-agent への A2A クライアント
  - services/_shared/llm.py        … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py … MCP streamable-http クライアント
  - services/returns_agent/graph.py … ハンドラ本体
"""

import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.returns_agent.graph import build_handler


def create_app():
    """returns-agent ASGI アプリを構築して返す。

    必須環境変数:
      - ORDERS_MCP_URL:   orders MCP サーバのベース URL（未設定で起動エラー）
      - ESCALATION_URL:   escalation-agent の URL（二次委譲先。未設定で起動エラー）

    任意環境変数:
      - LLM_MODEL:        使用モデル（デフォルト: "claude-sonnet-4-6"）
      - RETURNS_URL:      この Agent の公開 URL（Agent Card に記載）

    Returns:
        Starlette アプリケーションインスタンス。
    """
    # ORDERS_MCP_URL は必須。orders MCP サーバの URL を環境変数で渡す。
    mcp = McpToolClient(os.environ["ORDERS_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"),
        # ESCALATION_URL も必須。注文不明時の A2A 二次委譲先として使う。
        # AgentClient は A2A JSON-RPC over HTTP クライアントで、
        # 呼び出し時に traceparent ヘッダを自動付与してトレースを伝播する。
        escalation=AgentClient(os.environ["ESCALATION_URL"]))
    return build_agent_app(
        name="returns-agent", description="Handles returns and order questions.",
        url=os.getenv("RETURNS_URL", "http://localhost:9004"), handler=handler)
