from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("frontend-api")


def create_app(triage):
    async def inquiries(request):
        body = await request.json()
        with _tracer.start_as_current_span("POST /inquiries"):
            answer = await triage.ask(body["text"])
        return JSONResponse({"answer": answer})

    return Starlette(routes=[Route("/inquiries", inquiries, methods=["POST"])])
