"""Shared A2A server wrapper.

Provides ``build_agent_app`` which wraps a simple async text handler in an
A2A-compliant ASGI application.

Public interface (consumed by Tasks 7/8/9 – do NOT change):
    build_agent_app(*, name, description, url, handler) -> ASGI app
    handler signature: async def (text: str) -> str
"""

from starlette.applications import Starlette
from starlette.routing import Route

from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes.agent_card_routes import create_agent_card_routes
from a2a.server.routes.jsonrpc_routes import create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types.a2a_pb2 import (
    AgentCapabilities,
    AgentCard,
    AgentInterface,
    AgentSkill,
    Message,
    Part,
    Role,
)
from a2a.utils.constants import DEFAULT_RPC_URL, TransportProtocol


class _HandlerExecutor(AgentExecutor):
    """Wraps a plain ``async def (text) -> str`` handler in the AgentExecutor ABC."""

    def __init__(self, handler):
        self._handler = handler

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        text = context.get_user_input()
        reply = await self._handler(text)

        # Build an agent Message with a single text Part
        msg = Message()
        msg.role = Role.Value("ROLE_AGENT")
        part: Part = msg.parts.add()
        part.text = reply

        await event_queue.enqueue_event(msg)

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError


def build_agent_app(*, name: str, description: str, url: str, handler) -> Starlette:
    """Build an A2A-compliant Starlette ASGI application.

    Args:
        name: Human-readable agent name (also used as the Agent Card ``name``).
        description: Short description of the agent.
        url: The public base URL for this agent (e.g. ``http://localhost:8001``).
        handler: ``async def (text: str) -> str`` — the agent's business logic.

    Returns:
        A Starlette ASGI application.
    """
    # The JSON-RPC endpoint lives at DEFAULT_RPC_URL ("/") relative to the base
    # URL, so the absolute RPC URL is url + DEFAULT_RPC_URL.
    rpc_url_absolute = url.rstrip("/") + DEFAULT_RPC_URL  # e.g. "http://test/"

    card = AgentCard(
        name=name,
        description=description,
        version="0.1.0",
        default_input_modes=["text"],
        default_output_modes=["text"],
        capabilities=AgentCapabilities(streaming=False),
        supported_interfaces=[
            AgentInterface(
                url=rpc_url_absolute,
                protocol_binding=TransportProtocol.JSONRPC,
                protocol_version="1.0",
            )
        ],
        skills=[
            AgentSkill(
                id="default",
                name=name,
                description=description,
                tags=["support"],
            )
        ],
    )

    task_store = InMemoryTaskStore()
    executor = _HandlerExecutor(handler)
    request_handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=task_store,
        agent_card=card,
    )

    routes = create_agent_card_routes(agent_card=card) + create_jsonrpc_routes(
        request_handler=request_handler,
        rpc_url=DEFAULT_RPC_URL,
    )

    return Starlette(routes=routes)
