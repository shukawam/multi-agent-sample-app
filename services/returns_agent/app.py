import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.returns_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["ORDERS_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"),
        escalation=AgentClient(os.environ["ESCALATION_URL"]))
    return build_agent_app(
        name="returns-agent", description="Handles returns and order questions.",
        url=os.getenv("RETURNS_URL", "http://localhost:9004"), handler=handler)
