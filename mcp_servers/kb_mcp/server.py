"""
kb_mcp/server.py — ナレッジベース検索 MCP サーバ。

エージェントが「よくある質問・手順」を参照するためのツールを提供する。
FastMCP を streamable-http トランスポートで起動し、エージェントから MCP プロトコル越しに呼ばれる。

【アーキテクチャ上の位置付け】
  tech-support-agent / billing-agent などの専門エージェントが、
  LangGraph 内部ループの中でこのサーバの search_knowledge_base ツールを呼ぶ。

【仕込み問題: SEED_MCP_LATENCY】
  _kb_tool() が maybe_inject_latency() で意図的に遅延を挿入する。
  MCP サーバ自体はスパンを生成しないため、この遅延はサーバ側には記録されない。
  クライアント（エージェント側）の execute_tool スパンの所要時間としてのみ現れる。
  トレースを見たとき「ツール呼び出しが遅い原因がサーバ側か転送側か分からない」という
  観測の難しさを体験させるための教材フォルトである。
"""

import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.kb_mcp.data import KB_DOCS
from services._shared.faults import maybe_inject_latency

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
# FASTMCP_PORT: MCP サーバが Listen するポート番号。compose.yaml でコンテナごとに異なる値を渡す。
_port = int(os.environ.get("FASTMCP_PORT", 8000))
mcp = FastMCP("kb-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def search_kb(query: str) -> list[dict]:
    """
    ナレッジベースをキーワード検索し、ヒットした記事リストを返す純粋関数。

    @mcp.tool() デコレータを持たないため、MCP ツールとして登録されない。
    テスト・再利用が容易な純粋関数として分離しておき、ツール側から呼ぶ構造にしている。

    引数:
        query: ユーザーの問い合わせ文字列（スペース区切りで AND 検索）

    戻り値:
        ヒットした記事の dict リスト（ヒット無しは空リスト）
    """
    q = query.lower()
    hits = []
    for doc in KB_DOCS:
        # タイトル・本文・キーワードをまとめて検索対象にする
        haystack = " ".join([doc["title"], doc["text"], *doc["keywords"]]).lower()
        if any(term in haystack for term in q.split()):
            hits.append(doc)
    return hits


async def _kb_tool(query: str) -> list[dict]:
    """
    search_kb のラッパ。@mcp.tool() から呼ばれる実処理層。

    フォルト注入（SEED_MCP_LATENCY）はここで行う。
    このレイヤを挟むことで、将来的な副作用（キャッシュ・認証・計装など）を
    純粋な検索ロジック（search_kb）から切り離せる。

    【重要】このスパンはサーバ側には記録されない。
    クライアント（エージェント）が呼ぶ execute_tool スパンの duration として観測される。
    """
    # Seeded latency spike (SEED_MCP_LATENCY): a slow data source. Surfaces on the
    # client-side execute_tool span duration — kb-mcp emits no span of its own.
    await maybe_inject_latency()
    return search_kb(query)


@mcp.tool()
async def search_knowledge_base(query: str) -> list[dict]:
    """
    ナレッジベースからクエリに関連する記事を検索して返すツール。

    エージェントが呼ぶ MCP ツール名は "search_knowledge_base" でなければならない。
    @mcp.tool() はこの関数名をそのままツール名として登録するため、
    エージェント側の呼び出し名とここの関数名を必ず一致させること。
    実処理は _kb_tool() に委譲し、フォルト注入を含む非同期処理を行う。
    """
    return await _kb_tool(query)


if __name__ == "__main__":
    # streamable-http: HTTP ヘッダでトレースコンテキスト（traceparent）を伝播できる。
    # stdio トランスポートではヘッダが使えずコンテキスト伝播がアウトオブバンドになるため、
    # コンテナ構成では streamable-http を選択する。
    mcp.run(transport="streamable-http")
