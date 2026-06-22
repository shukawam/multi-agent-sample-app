from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("escalation-agent")
_SYSTEM = ("You are a support escalation assistant. Summarize the customer's unresolved "
           "issue in one sentence suitable for a human support ticket.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent escalation-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "escalation-agent")
            summary = (await llm.chat(model=model, system=_SYSTEM, prompt=text)).text
            ticket = await mcp.call_tool(
                "create_ticket", {"summary": summary, "category": "general"})
            ticket_id = ticket["id"] if isinstance(ticket, dict) else str(ticket)
            return f"Escalated to a human agent. Ticket {ticket_id} created."
    return handler
