"""A2A サーバラッパ: シンプルなハンドラ関数を A2A 準拠 ASGI アプリに変換する。

A2A（Agent-to-Agent）プロトコルは JSON-RPC over HTTP で動作する。
このモジュールの `build_agent_app` に `async def (text: str) -> str` の
ハンドラを渡すだけで、A2A 準拠の Starlette ASGI アプリが得られる。

生成される ASGI アプリが提供するルート:
  - Agent Card エンドポイント: エージェントのメタ情報（名前・スキル・URL など）を返す
  - JSON-RPC エンドポイント: `DEFAULT_RPC_URL` でメッセージを受信・処理する

OTel との連携:
  OpenTelemetryMiddleware が ASGI レイヤで W3C traceparent ヘッダを抽出し、
  呼び出し元エージェントのトレースを継続する（新しいルートスパンを起こさない）。

公開インタフェース（Tasks 7/8/9 が依存するため変更禁止）:
    build_agent_app(*, name, description, url, handler) -> ASGI app
    handler シグネチャ: async def (text: str) -> str
"""

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types.a2a_pb2 import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Part,
    Role,
)
from a2a.utils.constants import DEFAULT_RPC_URL, TransportProtocol
from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware
from starlette.applications import Starlette
from starlette.middleware import Middleware


class _HandlerExecutor(AgentExecutor):
    """プレーンな `async def (text) -> str` ハンドラを AgentExecutor ABC でラップする。

    A2A SDK の AgentExecutor はリクエストコンテキストとイベントキューを扱う
    抽象クラスだが、ほとんどのエージェントは「テキストを受け取ってテキストを返す」
    だけでよいため、このクラスで煩雑さを隠蔽する。
    """

    def __init__(self, handler):
        self._handler = handler

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """リクエストのテキストを取り出してハンドラを呼び、結果を A2A Message で返す。"""
        text = context.get_user_input()
        reply = await self._handler(text)

        # エージェントの返答を A2A プロトコルの Message + Part 形式に組み立てる。
        # parts はテキストパーツ 1 個で構成するシンプルな形式。
        msg = Message()
        msg.role = Role.Value("ROLE_AGENT")
        part: Part = msg.parts.add()
        part.text = reply

        # イベントキューに積むことで A2A SDK がレスポンスとして返送する。
        await event_queue.enqueue_event(msg)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        # このリファレンス実装ではキャンセルは未実装。
        raise NotImplementedError


def build_agent_app(*, name: str, description: str, url: str, handler) -> Starlette:
    """A2A 準拠の Starlette ASGI アプリを構築する。

    Args:
        name: エージェントの人間可読な名前。Agent Card の `name` フィールドにもなる。
        description: エージェントの短い説明文。
        url: このエージェントの公開ベース URL（例: "http://localhost:8001"）。
            Agent Card の URL と JSON-RPC エンドポイントの組み立てに使用する。
        handler: `async def (text: str) -> str` — エージェントのビジネスロジック本体。

    Returns:
        OTel ASGI ミドルウェアを含む Starlette アプリ。
    """
    # JSON-RPC エンドポイントの絶対 URL を組み立てる。
    # DEFAULT_RPC_URL は "/" なので、"http://localhost:8001" + "/" = "http://localhost:8001/"。
    rpc_url_absolute = url.rstrip("/") + DEFAULT_RPC_URL  # e.g. "http://test/"

    # Agent Card: このエージェントのメタ情報。A2A クライアントが最初に取得して
    # 呼び出せるスキルや URL を確認するために使う（サービスディスカバリ的な役割）。
    card = AgentCard(
        name=name,
        description=description,
        version="0.1.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[
            AgentInterface(
                url=rpc_url_absolute,
                protocol_binding=TransportProtocol.JSONRPC,
                protocol_version="1.0",
            )
        ],
        skills=[
            AgentSkill(
                id="default",
                name=name,
                description=description,
                tags=["support"],
            )
        ],
    )

    # InMemoryTaskStore: A2A タスクの状態を in-process メモリに保持する。
    # スケールアウト時は Redis など外部ストアに差し替える必要がある。
    task_store = InMemoryTaskStore()
    executor = _HandlerExecutor(handler)
    request_handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=task_store,
        agent_card=card,
    )

    routes = create_agent_card_routes(agent_card=card) + create_jsonrpc_routes(
        request_handler=request_handler,
        rpc_url=DEFAULT_RPC_URL,
    )

    # サーバ側のトレースコンテキスト伝播:
    # A2A 呼び出し元（httpx + HTTPXClientInstrumentor）が outbound リクエストに
    # W3C traceparent ヘッダを注入する。この ASGI ミドルウェアがそれを抽出することで、
    # このエージェントのスパンが呼び出し元のトレースの子スパンとして繋がる。
    return Starlette(routes=routes, middleware=[Middleware(OpenTelemetryMiddleware)])
