from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.llm import LLMClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("triage-agent")


def build_handler(*, llm: LLMClient, model: str,
                  downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]:
    routes = ", ".join(downstreams)
    system = (f"Classify the support request into exactly one route key from: {routes}. "
              "Reply with only the route key, nothing else.")

    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            resp = await llm.chat(model=model, system=system, prompt=text)
            route = resp.text.strip().lower()
            if route not in downstreams:
                route = next(iter(downstreams))  # fallback to first route
            span.set_attribute("support.route", route)
            return await downstreams[route].ask(text)
    return handler
