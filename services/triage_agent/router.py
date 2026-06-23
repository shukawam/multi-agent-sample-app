from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.faults import is_fault_enabled
from services._shared.llm import LLMClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("triage-agent")

# Well-tuned classification prompt (the "good" baseline).
_GOOD_SYSTEM = ("Classify the support request into exactly one route key from: {routes}. "
                "Consider the topic carefully. Reply with only the route key, nothing else.")
# Seeded misrouting fault: a vague prompt that ignores the topic and biases the model.
_MISROUTING_SYSTEM = ("Pick one of: {routes}. Reply with only one word. "
                      "If unsure, just say the first one.")


def build_classifier(*, llm: LLMClient, model: str,
                     routes: list[str]) -> Callable[[str], Awaitable[str]]:
    lower_to_key = {r.lower(): r for r in routes}
    default_key = routes[0]
    routes_str = ", ".join(routes)

    async def classify(text: str) -> str:
        template = _MISROUTING_SYSTEM if is_fault_enabled("misrouting") else _GOOD_SYSTEM
        system = template.format(routes=routes_str)
        resp = await llm.chat(model=model, system=system, prompt=text)
        return lower_to_key.get(resp.text.strip().lower(), default_key)

    return classify


def build_handler(*, llm: LLMClient, model: str,
                  downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]:
    classify = build_classifier(llm=llm, model=model, routes=list(downstreams))

    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            if is_fault_enabled("misrouting"):
                span.set_attribute(A.SUPPORT_FAULT, "misrouting")
            route = await classify(text)
            span.set_attribute(A.SUPPORT_ROUTE, route)
            return await downstreams[route].ask(text)
    return handler
