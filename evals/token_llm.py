from evals.tokens import estimate_tokens
from services._shared.llm import LLMResponse


class RecordingTokenLLMClient:
    """Deterministic LLMClient that sets input_tokens from the prompt length and
    logs each call's input token count (no network). Lets the cost eval measure
    prompt bloat without a real provider."""

    def __init__(self):
        self.input_tokens_log: list[int] = []

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        tokens = estimate_tokens(prompt)
        self.input_tokens_log.append(tokens)
        return LLMResponse(text="answer", model=model, input_tokens=tokens,
                           output_tokens=5, finish_reason="stop")
