import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.tech_support_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["KB_MCP_URL"])  # required — no default, unlike other env vars
    llm = gateway_llm_from_env()
    model = os.getenv("LLM_MODEL", "claude-sonnet-4-6")
    handler = build_handler(mcp=mcp, llm=llm, model=model)
    return build_agent_app(
        name="tech-support-agent", description="Answers technical questions using the KB.",
        url=os.getenv("TECH_SUPPORT_URL", "http://localhost:9002"), handler=handler)
