from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("billing-agent")
_SYSTEM = ("You are a billing support agent. Answer using ONLY the provided invoice context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent billing-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "billing-agent")
            invoices = await mcp.call_tool("lookup_invoices", {"query": text})
            context = "\n\n".join(
                f"Invoice {i['invoice_id']} (acct {i['account_id']}): "
                f"{i['status']}, ${i['amount']}" for i in (invoices or []))
            prompt = f"Invoice context:\n{context}\n\nUser question: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
