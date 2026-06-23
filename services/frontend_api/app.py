"""frontend-api の ASGI アプリ定義。

システム上の位置: [User] → frontend-api（このファイル）→ triage-agent（A2A）
役割: HTTP POST /inquiries を受け取り、triage エージェントへ委譲して回答を返す。
このサービスがトレースの「ルートスパン」起点になる。
"""

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from services._shared.obs.telemetry import get_tracer

# このサービスが出すスパンに紐付くトレーサー名。Tempo で "frontend-api" として見える。
_tracer = get_tracer("frontend-api")


def create_app(triage):
    """Starlette アプリを生成して返す。

    Args:
        triage: triage エージェントへの A2A クライアント（AgentClient）。
                依存注入により、テスト時はモックに差し替えられる。
    """

    async def inquiries(request):
        """POST /inquiries ハンドラ。

        リクエストボディ {"text": "..."} を受け取り、triage に委譲した回答を返す。
        "POST /inquiries" スパンがトレースのルートになり、
        その子スパンとして triage-agent への A2A 呼び出しスパンがぶら下がる。
        """
        body = await request.json()
        # ルートスパンを開始。以降の A2A 呼び出しはこのスパンの子になる。
        # OTel の Context Propagation（traceparent ヘッダ）により、
        # triage-agent まで同一トレースIDが伝播する。
        with _tracer.start_as_current_span("POST /inquiries"):
            answer = await triage.ask(body["text"])
        return JSONResponse({"answer": answer})

    return Starlette(routes=[Route("/inquiries", inquiries, methods=["POST"])])
