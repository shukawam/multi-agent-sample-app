from collections.abc import Awaitable, Callable

from services._shared.faults import is_fault_enabled, maybe_bloat_context
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("tech-support-agent")
_SYSTEM = ("You are a technical support agent. Answer ONLY using the provided "
           "knowledge-base context. If the context is empty, say you don't know.")

# Returned by the groundedness guard when retrieval finds nothing (no LLM call).
ABSTENTION_MESSAGE = "I don't have information on that in the knowledge base."


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent tech-support-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "tech-support-agent")
            hits = await mcp.call_tool("search_knowledge_base", {"query": text}) or []
            span.set_attribute(A.SUPPORT_KB_HITS, len(hits))
            if not hits:
                if not is_fault_enabled("hallucination"):
                    # Groundedness guard: abstain rather than answer without context.
                    return ABSTENTION_MESSAGE
                # Fault active: answer anyway with no grounding -> hallucination risk.
                span.set_attribute(A.SUPPORT_FAULT, "hallucination")
            context = "\n\n".join(f"{h['title']}: {h['text']}" for h in hits)
            context = maybe_bloat_context(context)
            if is_fault_enabled("cost_bloat"):
                span.set_attribute(A.SUPPORT_FAULT, "cost_bloat")
            prompt = f"Knowledge base context:\n{context}\n\nUser question: {text}"
            resp = await llm.chat(model=model, system=_SYSTEM, prompt=prompt)
            return resp.text
    return handler
