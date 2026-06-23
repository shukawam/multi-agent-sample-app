"""レイテンシ評価（eval）用のインプロセス KB ツールクライアント。

実際の MCP サーバをネットワーク越しに呼ぶ代わりに、KB ツール関数をプロセス内で直接呼び出す。
SEED_MCP_LATENCY フォルトは KB ツール関数の内部で処理されるため、
ネットワーク通信を省きながらも「仕込みレイテンシが加わった状態」を正確に再現できる。
"""

from mcp_servers.kb_mcp.server import _kb_tool


class LatentKbToolClient:
    """KB ツール関数をプロセス内で直接実行するレイテンシ評価用クライアント。

    `McpToolClient.call_tool(name, arguments)` と同じシグネチャを持つため、
    tech-support ハンドラのコードを変更せずに利用できる。
    `_kb_tool` が SEED_MCP_LATENCY に従う遅延を含むため、
    ライブ MCP サーバと同じ仕込みレイテンシをネットワーク不要で体験できる。
    """

    async def call_tool(self, name: str, arguments: dict) -> list:
        # name 引数はここでは使わない（KB ツールは 1 種類のみ）。
        return await _kb_tool(arguments["query"])
