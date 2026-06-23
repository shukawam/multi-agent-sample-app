"""
billing_mcp/server.py — 請求書検索 MCP サーバ。

billing-agent が顧客の請求情報を照会するためのツールを提供する。
FastMCP を streamable-http トランスポートで起動し、MCP プロトコル越しに呼ばれる。

【アーキテクチャ上の位置付け】
  billing-agent が LangGraph 内部ループの中で lookup_invoices ツールを呼ぶ。
  ツール名 "lookup_invoices" はエージェントのシステムプロンプトや
  ToolNode の設定と一致していなければならない（名前不一致はサイレントに失敗する）。
"""

import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.billing_mcp.data import INVOICES

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
# FASTMCP_PORT: compose.yaml でコンテナごとに異なるポート（billing-mcp は 8001）を指定する。
_port = int(os.environ.get("FASTMCP_PORT", 8001))
mcp = FastMCP("billing-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def search_invoices(query: str) -> list[dict]:
    """
    請求書データをキーワード検索して返す純粋関数。

    @mcp.tool() を持たないため MCP ツールとして外部公開されない。
    ロジックを独立させることでユニットテストが容易になり、
    ツール側（lookup_invoices）は薄いラッパとして保てる。

    引数:
        query: アカウント ID・請求書 ID・ステータスなどを含む検索文字列

    戻り値:
        ヒットした請求書の dict リスト（ヒット無しは空リスト）
    """
    q = query.lower()
    hits = []
    for inv in INVOICES:
        # account_id / invoice_id / status / keywords を横断して検索する
        haystack = " ".join(
            [inv["account_id"], inv["invoice_id"], inv["status"], *inv["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(inv)
    return hits


@mcp.tool()
def lookup_invoices(query: str) -> list[dict]:
    """
    クエリ（アカウント ID・請求書 ID・ステータスなど）に関連する請求書を検索して返すツール。

    エージェントが呼ぶ MCP ツール名は関数名 "lookup_invoices" と一致する必要がある。
    @mcp.tool() はこの関数名をそのままツール名として登録するため、
    エージェント側の呼び出し名とここの関数名を必ず合わせること。
    実処理は search_invoices() に委譲する。
    """
    return search_invoices(query)


if __name__ == "__main__":
    # streamable-http: HTTP ヘッダでトレースコンテキスト（traceparent）を伝播できる。
    # stdio ではヘッダが使えないため、コンテナ構成では streamable-http を選択する。
    mcp.run(transport="streamable-http")
