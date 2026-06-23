"""billing-agent のコアロジック（ハンドラ）。

triage-agent から A2A で受け取った問い合わせを処理する。
billing MCP サーバの `lookup_invoices` ツールで請求書を検索し、
その結果を LLM へのプロンプトに埋め込んで回答を生成する（接地ガード）。
tech-support-agent と同型の実装で、MCP ツール名と LLM モデルが異なるだけ。

依存:
  - services/_shared/llm.py      … Kong AI Gateway 経由の LLM クライアント
  - services/_shared/mcp_client.py … MCP streamable-http クライアント
  - services/_shared/obs/        … OTel 計装ヘルパ・属性定数
"""

from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

# このエージェントが出力するスパンのスコープ名。
# Tempo でトレースを絞り込む際のサービス識別子になる。
_tracer = get_tracer("billing-agent")

# 接地（グラウンディング）ガードのシステムプロンプト。
# "ONLY the provided invoice context" という制約が重要で、
# MCP で取得したコンテキスト外の情報を LLM が作り話するのを防ぐ。
# コンテキストが空の場合は "I don't know" と答えさせることで
# ハルシネーションを観測しやすくする教材設計になっている。
_SYSTEM = ("You are a billing support agent. Answer using ONLY the provided invoice context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    """billing-agent のリクエストハンドラを生成して返す。

    クロージャとして mcp・llm・model を保持するため、
    FastAPI の起動時に一度だけ呼んで handler を使い回す設計にしている。

    Args:
        mcp:   billing MCP サーバへの接続クライアント。`lookup_invoices` を呼ぶ。
        llm:   Kong AI Gateway 経由の LLM クライアント。
        model: 使用するモデル ID（例: "claude-sonnet-4-6"）。
               環境変数 LLM_MODEL で上書き可能。

    Returns:
        text (str) → str の非同期呼び出し可能オブジェクト（ハンドラ関数）。
        A2A ライブラリがこれを呼び出し、戻り値をレスポンスとして返す。
    """
    async def handler(text: str) -> str:
        # invoke_agent スパンはエージェント単位の処理境界を表す。
        # triage-agent が作った親スパンの子として連結されるため、
        # トレース全体で「triage → billing」の呼び出し連鎖が可視化される。
        with _tracer.start_as_current_span("invoke_agent billing-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "billing-agent")

            # MCP ツール `lookup_invoices` を呼んで請求書を取得する。
            # MCP は streamable-http トランスポートを使うため、
            # HTTP ヘッダ経由でトレースコンテキスト（traceparent）が伝播し
            # MCP サーバ側のスパンもこのトレースに繋がる。
            invoices = await mcp.call_tool("lookup_invoices", {"query": text})

            # 取得した請求書リストを LLM が読めるテキスト形式に整形する。
            # invoices が None や空リストのときは context が空文字列になり、
            # _SYSTEM の接地ガードが "don't know" の回答を促す。
            context = "\n\n".join(
                f"Invoice {i['invoice_id']} (acct {i['account_id']}): "
                f"{i['status']}, ${i['amount']}" for i in (invoices or []))

            # コンテキストをプロンプトへ埋め込む（Retrieval-Augmented Generation 相当）。
            # _SYSTEM がコンテキスト外の情報を禁止しているので、
            # LLM はここで渡した請求書情報のみを根拠に回答する。
            prompt = f"Invoice context:\n{context}\n\nUser question: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
