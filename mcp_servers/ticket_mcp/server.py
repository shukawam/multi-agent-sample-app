"""
ticket_mcp/server.py — サポートチケット作成 MCP サーバ。

escalation-agent や各専門エージェントが人間フォローアップ用チケットを起票するための
ツールを提供する。
FastMCP を streamable-http トランスポートで起動し、MCP プロトコル越しに呼ばれる。

【ステートフルな設計】
  他の MCP サーバは読み取り専用（参照系）だが、ticket-mcp は data.TICKETS リストに
  チケットを追記する書き込み系サーバである。プロセスが生きている間はメモリに蓄積される。
  ID 採番も data.TICKETS の長さで行うため、再起動するとリセットされる点に注意。

【アーキテクチャ上の位置付け】
  escalation-agent が A2A でエスカレーションを受け取った後、
  create_ticket ツールを呼んでチケットを起票する。
"""

import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.ticket_mcp import data

# FastMCP は既定で 127.0.0.1 にバインドするため、他コンテナから到達できない。
# コンテナ間で叩けるよう 0.0.0.0 を既定にする（env で上書き可）。
_host = os.environ.get("FASTMCP_HOST", "0.0.0.0")
# FASTMCP_PORT: compose.yaml でコンテナごとに異なるポート（ticket-mcp は 8003）を指定する。
_port = int(os.environ.get("FASTMCP_PORT", 8003))
mcp = FastMCP("ticket-mcp", json_response=True, stateless_http=True, host=_host, port=_port)


def create_ticket_record(summary: str, category: str = "general") -> dict:
    """
    チケットレコードを生成し data.TICKETS に追記して返す純粋関数。

    @mcp.tool() を持たないため MCP ツールとして外部公開されない。
    ロジックを独立させることでユニットテストが容易になり、
    ツール側（create_ticket）は薄いラッパとして保てる。

    【ID 採番の仕組み】
    TKT-{現在のチケット数 + 1} という連番で採番する。
    data.TICKETS はプロセスをまたいで共有されるモジュールレベルのリストのため、
    同一プロセス内では採番が一意に保たれる。再起動するとリセットされる。

    副作用:
        data.TICKETS にチケットを追加する（ステートフル）

    引数:
        summary: チケットの要約文
        category: チケットカテゴリ（デフォルト "general"）

    戻り値:
        生成されたチケットの dict（id, summary, category, status を含む）
    """
    ticket = {
        "id": f"TKT-{len(data.TICKETS) + 1}",
        "summary": summary,
        "category": category,
        "status": "open",
    }
    data.TICKETS.append(ticket)
    return ticket


@mcp.tool()
def create_ticket(summary: str, category: str = "general") -> dict:
    """
    人間フォローアップ用のサポートチケットを作成して返すツール。

    エージェントが呼ぶ MCP ツール名は関数名 "create_ticket" と一致する必要がある。
    @mcp.tool() はこの関数名をそのままツール名として登録するため、
    エージェント側の呼び出し名とここの関数名を必ず合わせること。
    実処理は create_ticket_record() に委譲する。

    このツールは副作用（data.TICKETS への追記）を持つ書き込み系ツールである。
    """
    return create_ticket_record(summary, category)


if __name__ == "__main__":
    # streamable-http: HTTP ヘッダでトレースコンテキスト（traceparent）を伝播できる。
    # stdio ではヘッダが使えないため、コンテナ構成では streamable-http を選択する。
    mcp.run(transport="streamable-http")
