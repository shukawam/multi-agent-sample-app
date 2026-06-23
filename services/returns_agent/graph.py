"""returns-agent のコアロジック（ハンドラ）。

triage-agent から A2A で委譲された返品・注文問い合わせを処理する。

処理フローの特徴:
  1. orders MCP サーバの `lookup_order` ツールで注文を検索する。
  2. **注文が見つからない場合**は LLM を呼ばずに即座に escalation-agent へ A2A 二次委譲する。
     これが「LLM を呼ぶ前に短絡する」設計で、深い A2A 連鎖（triage → returns → escalation）
     を作り出す教材上の重要ポイント。Tempo のトレースで 3 階層の呼び出しが可視化される。
  3. 注文が見つかった場合は LLM にコンテキストを渡して回答を生成する（接地ガード）。

`support.escalated` 属性を True に設定することで、
ダッシュボード上で「エスカレーションが発生したトレース」を絞り込める。

依存:
  - services/_shared/a2a_client.py   … escalation-agent への A2A クライアント
  - services/_shared/llm.py          … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py   … MCP streamable-http クライアント
  - services/_shared/obs/            … OTel 計装ヘルパ・属性定数
"""

from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

# このエージェントが出力するスパンのスコープ名。
_tracer = get_tracer("returns-agent")

# 接地（グラウンディング）ガード。注文コンテキスト外の情報を使わせない。
_SYSTEM = ("You are a returns support agent. Answer using ONLY the provided order context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str,
    escalation: AgentClient | None = None,
) -> Callable[[str], Awaitable[str]]:
    """returns-agent のリクエストハンドラを生成して返す。

    Args:
        mcp:        orders MCP サーバへの接続クライアント。`lookup_order` を呼ぶ。
        llm:        Kong AI Gateway 経由の LLM クライアント。
        model:      使用するモデル ID（環境変数 LLM_MODEL で上書き可能）。
        escalation: escalation-agent への A2A クライアント。
                    注文が見つからない場合に二次委譲するために使う。
                    None の場合は escalation しない（テスト等で便利）。

    Returns:
        text (str) → str の非同期ハンドラ関数。
    """
    async def handler(text: str) -> str:
        # invoke_agent スパンで returns-agent 全体の処理範囲を囲む。
        # triage-agent のスパンが親になり、さらに escalation-agent を呼ぶと
        # その下にも子スパンが連なるため、3 階層のトレースが生まれる。
        with _tracer.start_as_current_span("invoke_agent returns-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "returns-agent")

            # MCP `lookup_order` で注文を検索する。
            # streamable-http トランスポートのため、traceparent ヘッダ経由で
            # トレースコンテキストが MCP サーバへ伝播し、MCP スパンも連結される。
            orders = await mcp.call_tool("lookup_order", {"query": text})

            if not orders and escalation is not None:
                # ===== 短絡エスカレーション（教材の核心部分）=====
                # 注文が見つからない場合、LLM に「知らない」と答えさせるより
                # 人間が対応できるよう即座にエスカレーションする。
                # LLM を呼ぶ前にここで return するのがポイント。
                #
                # `support.escalated = True` をスパン属性に付与することで、
                # Grafana / Tempo のクエリでエスカレーション発生トレースを
                # フィルタリングできる（観測可能性の実演）。
                span.set_attribute("support.escalated", True)

                # escalation.ask() は A2A JSON-RPC over HTTP で
                # escalation-agent にリクエストを送る非同期呼び出し。
                # このとき HTTP ヘッダに traceparent が付き、
                # triage → returns → escalation の 3 階層トレースが完成する。
                return await escalation.ask(text)

            # 注文が見つかった場合はコンテキストをテキスト形式に整形して LLM へ渡す。
            context = "\n\n".join(
                f"Order {o['order_id']} ({o['item']}): {o['status']}" for o in (orders or []))
            prompt = f"Order context:\n{context}\n\nUser request: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
