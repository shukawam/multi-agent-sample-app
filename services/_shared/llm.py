import json
from dataclasses import dataclass
from typing import Protocol

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import capture_content_enabled, get_tracer

_tracer = get_tracer("llm")


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str


def _set_genai_attrs(span, *, provider, model, system, prompt, resp: "LLMResponse"):
    span.set_attribute(A.GEN_AI_OPERATION_NAME, "chat")
    span.set_attribute(A.GEN_AI_PROVIDER_NAME, provider)
    span.set_attribute(A.GEN_AI_REQUEST_MODEL, model)
    span.set_attribute(A.GEN_AI_RESPONSE_MODEL, resp.model)
    span.set_attribute(A.GEN_AI_RESPONSE_FINISH_REASONS, [resp.finish_reason])
    span.set_attribute(A.GEN_AI_USAGE_INPUT_TOKENS, resp.input_tokens)
    span.set_attribute(A.GEN_AI_USAGE_OUTPUT_TOKENS, resp.output_tokens)
    if capture_content_enabled():
        span.set_attribute(A.GEN_AI_INPUT_MESSAGES, json.dumps(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}]))
        span.set_attribute(A.GEN_AI_OUTPUT_MESSAGES, json.dumps(
            [{"role": "assistant", "content": resp.text}]))


class LLMClient(Protocol):
    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse: ...


class FakeLLMClient:
    def __init__(self, reply: str, input_tokens: int = 10, output_tokens: int = 5,
                 finish_reason: str = "stop"):
        self._reply = reply
        self._in = input_tokens
        self._out = output_tokens
        self._fin = finish_reason

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        with _tracer.start_as_current_span(f"chat {model}") as span:
            resp = LLMResponse(self._reply, model, self._in, self._out, self._fin)
            _set_genai_attrs(span, provider="fake", model=model, system=system,
                             prompt=prompt, resp=resp)
            return resp


class AnthropicLLMClient:
    def __init__(self, client=None, max_tokens: int = 512):
        import anthropic
        self._client = client or anthropic.AsyncAnthropic()
        self._max_tokens = max_tokens

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        with _tracer.start_as_current_span(f"chat {model}") as span:
            msg = await self._client.messages.create(
                model=model, max_tokens=self._max_tokens, system=system,
                messages=[{"role": "user", "content": prompt}])
            resp = LLMResponse(
                text=msg.content[0].text, model=msg.model,
                input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens,
                finish_reason=msg.stop_reason or "stop")
            _set_genai_attrs(span, provider="anthropic", model=model, system=system,
                             prompt=prompt, resp=resp)
            return resp
