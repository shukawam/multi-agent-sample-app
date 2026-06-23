"""MCP ツール呼び出しクライアント（streamable-http トランスポート）。

MCP（Model Context Protocol）の streamable-http トランスポートを使って
MCP サーバのツールを呼び出す薄いラッパ。

streamable-http を選ぶ理由:
- HTTP ヘッダに W3C traceparent を乗せてトレースコンテキストを伝播できる。
- stdio トランスポートでは伝播がアウトオブバンドになり、1 トレースに繋げにくい。

各 call_tool 呼び出しは execute_tool スパンを生成し、
GEN_AI_TOOL_NAME / MCP_METHOD_NAME 属性を付与する。
"""

import json

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("mcp-client")


class McpToolClient:
    """streamable-http 経由で MCP サーバのツールを呼び出すクライアント。

    Args:
        base_url: MCP サーバのベース URL（例: "http://kb-mcp:8010/mcp"）。
    """

    def __init__(self, base_url: str):
        self._base_url = base_url

    async def call_tool(self, name: str, arguments: dict) -> list[dict] | dict | str | None:
        """MCP サーバのツールを呼び出し、結果を Python オブジェクトで返す。

        Args:
            name: 呼び出すツール名。MCP サーバ側の `@mcp.tool()` 関数名と完全一致が必要。
            arguments: ツールに渡す引数の辞書。

        Returns:
            ツールの戻り値。FastMCP が "result" キーでラップしている場合は自動で展開する。

        備考:
            - streamable_http_client と ClientSession は非同期コンテキストマネージャなので
              `async with` で接続・初期化・切断が自動管理される。
            - HTTPX 計装（telemetry.py の HTTPXClientInstrumentor）が有効なため、
              この HTTP 接続にも traceparent が自動注入され、MCP サーバ側のスパンと
              同一トレースに繋がる。
        """
        # execute_tool スパンを開いてツール呼び出し全体を計測する。
        with _tracer.start_as_current_span(f"execute_tool {name}") as span:
            span.set_attribute(A.GEN_AI_OPERATION_NAME, "execute_tool")
            span.set_attribute(A.GEN_AI_TOOL_NAME, name)
            # MCP プロトコルのメソッド名。常に "tools/call"。
            span.set_attribute(A.MCP_METHOD_NAME, "tools/call")

            async with streamable_http_client(self._base_url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    # initialize() を呼ぶことで MCP ハンドシェイクが完了し
                    # ツール一覧の取得やツール呼び出しが可能になる。
                    await session.initialize()
                    result = await session.call_tool(name, arguments)

            # FastMCP はレスポンスを structuredContent（構造化 JSON）と
            # content[].text（テキスト形式 JSON 文字列）の 2 つで返す。
            # structuredContent が存在する場合はそちらを優先する。
            structured = getattr(result, "structuredContent", None)
            if structured is not None:
                return _unwrap(structured)
            texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
            return _unwrap(json.loads(texts[0])) if texts else None


def _unwrap(value):
    """FastMCP のラッパ形式 {"result": ...} を展開して中身を返す。

    FastMCP はリストや文字列など「オブジェクト以外」のツール戻り値を
    JSON-Schema の output contract を満たすために {"result": <実際の値>} で包む。
    辞書（プレーンオブジェクト）はそのまま返す（二重展開を避けるため）。

    Args:
        value: FastMCP から受け取った値。

    Returns:
        {"result": x} 形式なら x を返す。それ以外はそのまま返す。
    """
    # キーが "result" のみの辞書の場合だけアンラップする。
    if isinstance(value, dict) and list(value.keys()) == ["result"]:
        return value["result"]
    return value
