"""tech-support エージェントの ASGI アプリ定義。

A2A プロトコルでリクエストを受け付け、KB 検索（MCP）と LLM を組み合わせて
技術的な問い合わせに回答する（RAG パターン）。

依存:
- services/_shared/a2a_app.py: A2A サーバの共通ラッパ。
- services/_shared/mcp_client.py: MCP ツール呼び出しクライアント。
- services/tech_support_agent/graph.py: KB 検索 → 接地回答ロジック。
"""

import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.tech_support_agent.graph import build_handler


def create_app():
    """tech-support エージェントの ASGI アプリを生成して返す。

    KB_MCP_URL は必須環境変数（デフォルト値なし）。未設定の場合は起動時に
    KeyError が発生するため、docker compose の environment セクションで
    必ず設定する。
    """
    # KB MCP サーバへの接続先。streamable-http トランスポートを使う。
    # KB_MCP_URL が未設定だと KeyError で即座に落ちる（意図的な早期失敗）。
    mcp = McpToolClient(os.environ["KB_MCP_URL"])  # required — no default, unlike other env vars
    llm = gateway_llm_from_env()
    # LLM_MODEL で使うモデルを切り替えられる。
    # デフォルトは claude-sonnet-4-6（技術的な回答精度を優先）。
    model = os.getenv("LLM_MODEL", "claude-sonnet-4-6")
    handler = build_handler(mcp=mcp, llm=llm, model=model)
    return build_agent_app(
        name="tech-support-agent", description="Answers technical questions using the KB.",
        url=os.getenv("TECH_SUPPORT_URL", "http://localhost:9002"), handler=handler)
