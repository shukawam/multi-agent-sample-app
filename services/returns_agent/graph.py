from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("returns-agent")
_SYSTEM = ("You are a returns support agent. Answer using ONLY the provided order context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str,
    escalation: AgentClient | None = None,
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent returns-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "returns-agent")
            orders = await mcp.call_tool("lookup_order", {"query": text})
            if not orders and escalation is not None:
                span.set_attribute("support.escalated", True)
                return await escalation.ask(text)
            context = "\n\n".join(
                f"Order {o['order_id']} ({o['item']}): {o['status']}" for o in (orders or []))
            prompt = f"Order context:\n{context}\n\nUser request: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
