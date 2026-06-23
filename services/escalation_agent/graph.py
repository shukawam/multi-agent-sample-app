"""escalation-agent のコアロジック（ハンドラ）。

自動解決できなかった問い合わせを人間の担当者へ引き継ぐ役割を担う、
マルチエージェント構成の末端エージェント。

処理フロー:
  1. LLM を使って問い合わせを 1 文の要約に変換する（チケット本文に使いやすい形に整形）。
  2. ticket MCP サーバの `create_ticket` ツールでチケットを作成する。
  3. チケット ID を含む確認メッセージをユーザーに返す。

escalation-agent は returns-agent から A2A 二次委譲されるケースがあり、
そのときのトレースは triage → returns → escalation の 3 階層になる。
この深いネストが「観測可能性の教材」として機能する。

依存:
  - services/_shared/llm.py          … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py   … MCP streamable-http クライアント
  - services/_shared/obs/            … OTel 計装ヘルパ・属性定数
"""

from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

# このエージェントが出力するスパンのスコープ名。
_tracer = get_tracer("escalation-agent")

# 要約生成用システムプロンプト。チケット作成に適した 1 文の要約を求める。
# LLM の出力が長すぎると ticket MCP 側で問題が起きることがあるため
# "one sentence" と明示的に制約している。
_SYSTEM = ("You are a support escalation assistant. Summarize the customer's unresolved "
           "issue in one sentence suitable for a human support ticket.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    """escalation-agent のリクエストハンドラを生成して返す。

    Args:
        mcp:   ticket MCP サーバへの接続クライアント。`create_ticket` を呼ぶ。
        llm:   Kong AI Gateway 経由の LLM クライアント。
        model: 使用するモデル ID（環境変数 LLM_MODEL で上書き可能）。
               デフォルトは "gpt-4o-mini"（billing/returns の claude と異なる）。
               複数プロバイダ使用の教材例として意図的に異なるモデルを使っている。

    Returns:
        text (str) → str の非同期ハンドラ関数。
    """
    async def handler(text: str) -> str:
        # invoke_agent スパンで escalation-agent の処理範囲を囲む。
        # returns-agent から A2A で呼ばれた場合、このスパンは
        # returns-agent の invoke_agent スパンの子として連なり、
        # triage → returns → escalation の 3 階層が 1 トレースに現れる。
        with _tracer.start_as_current_span("invoke_agent escalation-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "escalation-agent")

            # まず LLM で問い合わせ内容を 1 文に要約する。
            # この LLM 呼び出しは gpt-4o-mini（OpenAI）で行われる。
            # Anthropic モデルを使う他のエージェントと対比することで、
            # Kong AI Gateway がマルチプロバイダに振り分けていることを
            # Grafana のトレースで確認できる。
            summary = (await llm.chat(model=model, system=_SYSTEM, prompt=text)).text

            # ticket MCP サーバに `create_ticket` ツール呼び出しを送る。
            # summary を本文として渡し、category は汎用の "general" を使用。
            # MCP は streamable-http なので traceparent ヘッダ経由でトレース伝播する。
            ticket = await mcp.call_tool(
                "create_ticket", {"summary": summary, "category": "general"})

            # `create_ticket` の戻り値は dict（{"id": "..."}）またはスカラ。
            # MCP ツール実装によって型が変わりうるため、両パターンに対応する。
            ticket_id = ticket["id"] if isinstance(ticket, dict) else str(ticket)
            return f"Escalated to a human agent. Ticket {ticket_id} created."
    return handler
