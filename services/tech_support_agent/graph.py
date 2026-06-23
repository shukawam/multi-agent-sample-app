"""tech-support エージェントのコアロジック（KB 検索 → 接地回答）。

役割: MCP サーバ（kb-mcp）の search_knowledge_base ツールでナレッジベースを検索し、
ヒットした文書を文脈として LLM に渡して回答を生成する（RAG パターン）。

仕込み問題:
- SEED_HALLUCINATION=true: 接地（グラウンディング）ガードを無効化し、
  KB ヒット 0 でも LLM を呼んで幻覚（hallucination）を誘発させる。
  support.fault="hallucination" 属性で観測できる。
- SEED_COST_BLOAT=true: maybe_bloat_context でプロンプトを膨張させ、
  gen_ai.usage.input_tokens と Kong の ai_llm_tokens_total メトリクスを急増させる。
  support.fault="cost_bloat" 属性で観測できる。

観測ポイント:
- support.kb_hits: 検索ヒット件数。0 件フォルト時の挙動を追跡するのに使う。
- "invoke_agent tech-support-agent" スパンの下に、MCP ツール呼び出しスパンと
  LLM 呼び出しスパン（llm.chat）が子として連なる。
"""

from collections.abc import Awaitable, Callable

from services._shared.faults import is_fault_enabled, maybe_bloat_context
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("tech-support-agent")

# システムプロンプト: KB の文脈のみを根拠に回答するよう指示する。
# 接地ガードと組み合わせることで、文脈なしの回答（幻覚）を防ぐ。
_SYSTEM = ("You are a technical support agent. Answer ONLY using the provided "
           "knowledge-base context. If the context is empty, say you don't know.")

# 接地（グラウンディング）ガードが発動したときに返す定型メッセージ。
# KB ヒット 0 かつ SEED_HALLUCINATION=false の場合に使われる。
# LLM を呼ばずにこの文字列を返すため、トークンコストが発生しない。
ABSTENTION_MESSAGE = "I don't have information on that in the knowledge base."


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    """tech-support ハンドラクロージャを構築して返す。

    Args:
        mcp: kb-mcp への MCP クライアント（search_knowledge_base ツールを呼ぶ）。
        llm: LLM クライアント（Kong AI Gateway 経由）。
        model: 使用するモデル名（例: "claude-sonnet-4-6"）。

    Returns:
        問い合わせテキストを受け取り、KB 接地した回答を返す非同期関数。
    """

    async def handler(text: str) -> str:
        """KB 検索 → 接地ガード判定 → LLM 回答生成の一連の処理を行う。

        "invoke_agent tech-support-agent" スパンの中に以下の子スパンが並ぶ:
        1. mcp.call_tool("search_knowledge_base") — MCP ツール呼び出しスパン。
        2. llm.chat(...) — LLM 呼び出しスパン（接地ガードをパスした場合のみ）。

        Tempo でこのスパンを開くと、KB ヒット件数（support.kb_hits）と
        フォルトの有無（support.fault）を1か所で確認できる。
        """
        with _tracer.start_as_current_span("invoke_agent tech-support-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "tech-support-agent")

            # MCP の streamable-http トランスポートで KB を検索する。
            # traceparent ヘッダが HTTP ヘッダ経由で渡るため、MCP スパンも
            # 同一トレースの子になる（stdio では伝播がアウトオブバンドになるため注意）。
            hits = await mcp.call_tool("search_knowledge_base", {"query": text}) or []

            # ヒット件数を属性として記録。0 件が続くなら KB の充実化が必要なサイン。
            span.set_attribute(A.SUPPORT_KB_HITS, len(hits))

            if not hits:
                if not is_fault_enabled("hallucination"):
                    # 接地ガード: 根拠なしに答えるよりも「知らない」と返す。
                    # LLM を呼ばないためトークンコストも発生しない。
                    return ABSTENTION_MESSAGE
                # SEED_HALLUCINATION=true の場合: ガードを解除して幻覚を誘発させる。
                # support.fault="hallucination" で Grafana アラートを設定できる。
                span.set_attribute(A.SUPPORT_FAULT, "hallucination")

            context = "\n\n".join(f"{h['title']}: {h['text']}" for h in hits)

            # SEED_COST_BLOAT=true の場合: 冗長テキストを追記してプロンプトを肥大化。
            # gen_ai.usage.input_tokens の急増としてメトリクスに現れる。
            context = maybe_bloat_context(context)
            if is_fault_enabled("cost_bloat"):
                # フォルト発動時のみ属性を付与してトレース上で識別可能にする。
                span.set_attribute(A.SUPPORT_FAULT, "cost_bloat")

            # KB 文書を文脈として LLM プロンプトに埋め込む（RAG）。
            prompt = f"Knowledge base context:\n{context}\n\nUser question: {text}"
            resp = await llm.chat(model=model, system=_SYSTEM, prompt=prompt)
            return resp.text

    return handler
