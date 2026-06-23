class ScriptedKbToolClient:
    """Deterministic KB tool client: returns injected hits per inquiry (no network).

    Matches the McpToolClient.call_tool(name, arguments) shape the tech-support
    handler uses, so the real handler logic runs unchanged in the eval.
    """

    def __init__(self, hits_by_inquiry: dict[str, list]):
        self._map = hits_by_inquiry

    async def call_tool(self, name: str, arguments: dict) -> list:
        return self._map.get(arguments["query"], [])
