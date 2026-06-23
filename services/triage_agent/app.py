import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import gateway_llm_from_env
from services.triage_agent.router import build_handler


def create_app():
    downstreams = {
        "tech": AgentClient(os.environ["TECH_SUPPORT_URL"]),
        "billing": AgentClient(os.environ["BILLING_URL"]),
        "returns": AgentClient(os.environ["RETURNS_URL"]),
    }
    handler = build_handler(
        llm=gateway_llm_from_env(),
        model=os.getenv("TRIAGE_LLM_MODEL", "claude-haiku-4-5-20251001"),
        downstreams=downstreams)
    return build_agent_app(
        name="triage-agent", description="Routes support requests to a specialist.",
        url=os.getenv("TRIAGE_URL", "http://localhost:9001"), handler=handler)
