"""escalation-agent の ASGI アプリケーション組み立て。

ticket MCP クライアントと LLM クライアントを組み合わせて
A2A 対応の Starlette アプリを生成する。

escalation-agent は他の専門エージェントとは異なり A2A 下流エージェントを持たない
（triage や returns から呼ばれる末端エージェント）。
また、意図的に LLM モデルを gpt-4o-mini（OpenAI）に設定しており、
Kong AI Gateway のマルチプロバイダ振り分けを Grafana で観測する教材例になっている。

依存:
  - services/_shared/a2a_app.py    … A2A エンドポイントを登録する共通ファクトリ
  - services/_shared/llm.py        … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py … MCP streamable-http クライアント
  - services/escalation_agent/graph.py … ハンドラ本体
"""

import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.escalation_agent.graph import build_handler


def create_app():
    """escalation-agent ASGI アプリを構築して返す。

    必須環境変数:
      - TICKET_MCP_URL: ticket MCP サーバのベース URL（未設定で起動エラー）

    任意環境変数:
      - LLM_MODEL:        使用モデル（デフォルト: "gpt-4o-mini"。OpenAI モデル）
      - ESCALATION_URL:   この Agent の公開 URL（Agent Card に記載）

    Returns:
        Starlette アプリケーションインスタンス。
    """
    # TICKET_MCP_URL は必須。ticket MCP サーバの URL を環境変数で渡す。
    mcp = McpToolClient(os.environ["TICKET_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        # デフォルトが "gpt-4o-mini"（他エージェントは claude 系モデル）。
        # Kong AI Gateway がリクエストを OpenAI にルーティングすることを
        # Langfuse や Grafana のトレースで確認できる教材設計。
        model=os.getenv("LLM_MODEL", "gpt-4o-mini"))
    return build_agent_app(
        name="escalation-agent", description="Creates support tickets for human follow-up.",
        url=os.getenv("ESCALATION_URL", "http://localhost:9005"), handler=handler)
