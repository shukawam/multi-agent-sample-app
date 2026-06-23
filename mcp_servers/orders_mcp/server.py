"""
orders_mcp/server.py — 注文検索 MCP サーバ。

returns-agent が顧客の注文情報を照会するためのツールを提供する。
FastMCP を streamable-http トランスポートで起動し、MCP プロトコル越しに呼ばれる。

【アーキテクチャ上の位置付け】
  returns-agent が lookup_order ツールを呼び、注文が見つからない（空リスト）場合に
  escalation-agent へのエスカレーションを発火する。
  「空結果 → エスカレーション」がこの MCP サーバの重要な観測シナリオである。
"""

import os
import re

from mcp.server.fastmcp import FastMCP

from mcp_servers.orders_mcp.data import ORDERS

# 注文 ID パターン（例: ord-100）を抽出する正規表現。
# クエリ文中に明示的な ID が含まれる場合は厳密 ID マッチに切り替えるために使う。
_ORDER_ID_RE = re.compile(r"ord-\d+")

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
# FASTMCP_PORT: compose.yaml でコンテナごとに異なるポート（orders-mcp は 8002）を指定する。
_port = int(os.environ.get("FASTMCP_PORT", 8002))
mcp = FastMCP("orders-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def search_orders(query: str) -> list[dict]:
    """
    注文データをキーワード検索して返す純粋関数。

    @mcp.tool() を持たないため MCP ツールとして外部公開されない。
    ロジックを独立させることでユニットテストが容易になり、
    ツール側（lookup_order）は薄いラッパとして保てる。

    【ID 厳密マッチの理由】
    クエリに "ord-XXX" 形式の注文 ID が含まれる場合は ID で絞り込む。
    「注文 ord-999 を返品したい」のような自然言語クエリでは
    "return" や "order" といった汎用語がキーワード検索にヒットしてしまい、
    存在しない ID でも別の注文が返ってしまう。
    それを防がないと「空リスト → エスカレーション」という観測シナリオが機能しない。

    引数:
        query: 注文 ID・商品名・ステータスなどを含む検索文字列

    戻り値:
        ヒットした注文の dict リスト（ヒット無しは空リスト = エスカレーション発火条件）
    """
    q = query.lower()
    # If the query names an explicit order id, match strictly by id. Otherwise a
    # natural-language request ("I want to return order ord-999") would leak generic
    # terms like "return"/"order" into the keyword match and pull in unrelated orders,
    # so an unknown id would never come back empty and the escalation path (empty →
    # escalate) could not fire.
    ids = set(_ORDER_ID_RE.findall(q))
    if ids:
        # 明示的な注文 ID があれば ID だけで絞り込み、キーワード検索を行わない
        return [o for o in ORDERS if o["order_id"].lower() in ids]
    hits = []
    for order in ORDERS:
        # 注文 ID・商品名・ステータス・キーワードをまとめて検索対象にする
        haystack = " ".join(
            [order["order_id"], order["item"], order["status"], *order["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(order)
    return hits


@mcp.tool()
def lookup_order(query: str) -> list[dict]:
    """
    クエリ（注文 ID・商品名・ステータスなど）に関連する注文を検索して返すツール。

    エージェントが呼ぶ MCP ツール名は関数名 "lookup_order" と一致する必要がある。
    @mcp.tool() はこの関数名をそのままツール名として登録するため、
    エージェント側の呼び出し名とここの関数名を必ず合わせること。
    実処理は search_orders() に委譲する。

    空リストが返った場合、returns-agent は escalation-agent へ A2A でエスカレーションする。
    """
    return search_orders(query)


if __name__ == "__main__":
    # streamable-http: HTTP ヘッダでトレースコンテキスト（traceparent）を伝播できる。
    # stdio ではヘッダが使えないため、コンテナ構成では streamable-http を選択する。
    mcp.run(transport="streamable-http")
