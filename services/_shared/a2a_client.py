"""A2A クライアントラッパ: 他エージェントへのテキストメッセージ送信を簡略化する。

A2A（Agent-to-Agent）プロトコルは JSON-RPC over HTTP で動作する。
このモジュールの AgentClient は:
  1. 相手エージェントの Agent Card を取得してエンドポイント URL を解決する
  2. SendMessageRequest を構築して JSON-RPC で送信する
  3. StreamResponse（protobuf oneof）からテキストを抽出して返す

トレースコンテキスト伝播:
  telemetry.py の HTTPXClientInstrumentor がすべての httpx リクエストに
  W3C traceparent ヘッダを自動注入する。そのため、このクライアントが送る
  HTTP リクエストには呼び出し元のトレース ID が乗り、受け取り側のエージェントで
  同じトレースのスパンとして継続される。手動での伝播コードは不要。

公開インタフェース（Tasks 7/8/9 が依存するため変更禁止）:
    class AgentClient(base_url, http_client=None)
    async def ask(self, text: str) -> str
"""

import os
import uuid

import httpx
from a2a.client import ClientConfig, create_client
from a2a.types.a2a_pb2 import Message, Part, Role, SendMessageRequest, StreamResponse

# httpx のデフォルトタイムアウトは 5 秒だが、A2A ホップ 1 回で
# LLM 分類 + 下流エージェント（LLM + MCP）まで連鎖するため不十分。
# 環境変数 A2A_CLIENT_TIMEOUT（秒）でオーバーライドできる。
_DEFAULT_TIMEOUT = float(os.environ.get("A2A_CLIENT_TIMEOUT", "120"))


class AgentClient:
    """シンプルなテキストやり取りのための A2A SDK クライアント薄ラッパ。

    Args:
        base_url: 呼び出し先エージェントのベース URL（例: "http://localhost:8001"）。
        http_client: テスト用に注入する httpx.AsyncClient。
            指定した場合（例: httpx.ASGITransport 利用時）は Card 解決とメッセージ送信に
            同じクライアントを使い回す。None の場合は呼び出しごとに新規作成する。
    """

    def __init__(self, base_url: str, http_client: httpx.AsyncClient | None = None):
        self._base_url = base_url
        self._http = http_client

    async def ask(self, text: str) -> str:
        """テキストメッセージを 1 件送信してエージェントの返答テキストを返す。

        Args:
            text: 送信するメッセージ文字列。

        Returns:
            エージェントが返した最初のテキストパーツ。

        Raises:
            ValueError: レスポンスにテキストパーツが見つからない場合。
        """
        # 外部から http_client が注入されていない場合は自前で作成し、終了時に閉じる。
        own_client = self._http is None
        http = self._http or httpx.AsyncClient(
            base_url=self._base_url, timeout=_DEFAULT_TIMEOUT)
        try:
            # create_client は Agent Card を取得してエンドポイント URL を解決する。
            # streaming=False: 今回は非ストリーミングの single-response モードを使う。
            config = ClientConfig(streaming=False, httpx_client=http)
            client = await create_client(self._base_url, client_config=config)

            # A2A SDK 1.1.0 では message_id が必須フィールド。UUIDv4 を生成して設定する。
            request = SendMessageRequest()
            request.message.message_id = str(uuid.uuid4())
            request.message.role = Role.Value("ROLE_USER")
            part: Part = request.message.parts.add()
            part.text = text

            # send_message はコルーチンではなく async generator を返す。
            # 非ストリーミングモードでも「1 件の StreamResponse を yield して終了」する
            # ジェネレータとして実装されているため、async for で受け取る。
            async for stream_resp in client.send_message(request):
                return _extract_text(stream_resp)

            raise ValueError("no response from agent")
        finally:
            if own_client:
                await http.aclose()


def _extract_text(resp: StreamResponse) -> str:
    """StreamResponse から最初のテキストパーツを取り出す。

    A2A SDK 1.1.0 は StreamResponse protobuf の oneof で
    `message` または `task` のどちらかをセットして返す。
    - message: シンプルなテキスト応答の場合（このリファレンス実装では通常これ）
    - task: エージェントが Task オブジェクト全体を返す場合（artifacts → status の順に探索）

    Args:
        resp: A2A SDK から受け取った StreamResponse。

    Returns:
        最初に見つかったテキスト文字列。

    Raises:
        ValueError: テキストパーツが見つからない場合。
    """
    # シンプルなテキスト応答（最も一般的なケース）
    if resp.HasField("message"):
        msg: Message = resp.message
        for p in msg.parts:
            if p.HasField("text"):
                return p.text

    # エージェントが Task を返した場合: artifacts を先に探し、なければ status メッセージを見る
    if resp.HasField("task"):
        task = resp.task
        for artifact in task.artifacts:
            for p in artifact.parts:
                if p.HasField("text"):
                    return p.text
        if task.status.HasField("message"):
            for p in task.status.message.parts:
                if p.HasField("text"):
                    return p.text

    raise ValueError("no text part in A2A response")
