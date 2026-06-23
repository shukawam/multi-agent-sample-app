"""Shared A2A client wrapper.

Provides ``AgentClient`` which resolves an agent card and sends a single
text message, returning the agent's text reply.

Public interface (consumed by Tasks 7/8/9 – do NOT change):
    class AgentClient(base_url, http_client=None)
    async def ask(self, text: str) -> str
"""

import os
import uuid

import httpx
from a2a.client import ClientConfig, create_client
from a2a.types.a2a_pb2 import Message, Part, Role, SendMessageRequest, StreamResponse

# httpx defaults to a 5s timeout, far too short for an A2A hop that fans out to
# an LLM classify + a downstream specialist (LLM + MCP). Use a generous default
# so the chain isn't cut off mid-call; override with A2A_CLIENT_TIMEOUT (seconds).
_DEFAULT_TIMEOUT = float(os.environ.get("A2A_CLIENT_TIMEOUT", "120"))


class AgentClient:
    """Thin wrapper around the A2A SDK client for simple text interactions.

    Args:
        base_url: The base URL of the remote agent
            (e.g. ``http://localhost:8001``).
        http_client: Optional injected ``httpx.AsyncClient``.  When supplied
            (e.g. in tests via ``httpx.ASGITransport``) the same client is
            reused for card resolution and message sending.  When *None* a
            fresh ``httpx.AsyncClient`` is created per call.
    """

    def __init__(self, base_url: str, http_client: httpx.AsyncClient | None = None):
        self._base_url = base_url
        self._http = http_client

    async def ask(self, text: str) -> str:
        """Send a single text message and return the agent's text reply.

        Args:
            text: The message to send.

        Returns:
            The agent's first text reply.

        Raises:
            ValueError: If no text part is found in the response.
        """
        own_client = self._http is None
        http = self._http or httpx.AsyncClient(
            base_url=self._base_url, timeout=_DEFAULT_TIMEOUT)
        try:
            config = ClientConfig(streaming=False, httpx_client=http)
            client = await create_client(self._base_url, client_config=config)

            # Build a SendMessageRequest with a single user text part.
            # message_id is a required field in A2A SDK 1.1.0.
            request = SendMessageRequest()
            request.message.message_id = str(uuid.uuid4())
            request.message.role = Role.Value("ROLE_USER")
            part: Part = request.message.parts.add()
            part.text = text

            # send_message is an async generator (not a coroutine)
            async for stream_resp in client.send_message(request):
                return _extract_text(stream_resp)

            raise ValueError("no response from agent")
        finally:
            if own_client:
                await http.aclose()


def _extract_text(resp: StreamResponse) -> str:
    """Walk a StreamResponse to the first text part.

    A2A SDK 1.1.0 returns a ``StreamResponse`` protobuf oneof with either
    ``message`` or ``task`` set.  For the simple text case we expect
    ``resp.message.parts[i].text``.
    """
    # Message case (most common for simple text agents)
    if resp.HasField("message"):
        msg: Message = resp.message
        for p in msg.parts:
            if p.HasField("text"):
                return p.text

    # Task case (agent returned a full Task)
    if resp.HasField("task"):
        task = resp.task
        # Try artifacts first, then status message
        for artifact in task.artifacts:
            for p in artifact.parts:
                if p.HasField("text"):
                    return p.text
        if task.status.HasField("message"):
            for p in task.status.message.parts:
                if p.HasField("text"):
                    return p.text

    raise ValueError("no text part in A2A response")
