"""接地性・コスト評価（eval）用のスクリプト済み KB ツールクライアント。

実際の MCP サーバやネットワークを使わずに、あらかじめ注入したドキュメントリストを返す。
"""


class ScriptedKbToolClient:
    """問い合わせごとに固定の KB ヒットリストを返す決定的 MCP ツールクライアント。

    `McpToolClient.call_tool(name, arguments)` と同じシグネチャを持つため、
    tech-support ハンドラのロジックを一切変えずに評価（eval）で利用できる。
    ネットワークや MCP サーバへの依存を排除することで、テストの決定性を保証する。

    Args:
        hits_by_inquiry: 問い合わせ文字列 → KB ドキュメントリストのマッピング辞書。
    """

    def __init__(self, hits_by_inquiry: dict[str, list]):
        self._map = hits_by_inquiry

    async def call_tool(self, name: str, arguments: dict) -> list:
        # arguments["query"] が問い合わせ文字列。マッピングになければ空リストを返す。
        return self._map.get(arguments["query"], [])
