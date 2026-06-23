import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.escalation_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["TICKET_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        model=os.getenv("LLM_MODEL", "claude-haiku-4-5-20251001"))
    return build_agent_app(
        name="escalation-agent", description="Creates support tickets for human follow-up.",
        url=os.getenv("ESCALATION_URL", "http://localhost:9005"), handler=handler)
