from services._shared.llm import LLMResponse


class ScriptedLLMClient:
    """Deterministic LLMClient: returns a fixed route per inquiry (no network).

    Lets the routing eval run without API keys. The reply text is the route key,
    matching what the triage classifier expects the model to output.
    """

    def __init__(self, route_by_inquiry: dict[str, str], default: str = "tech"):
        self._map = route_by_inquiry
        self._default = default

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        route = self._map.get(prompt, self._default)
        return LLMResponse(text=route, model=model, input_tokens=0,
                           output_tokens=0, finish_reason="stop")
