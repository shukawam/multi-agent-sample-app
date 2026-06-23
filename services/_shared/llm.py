import json
import os
import time
from dataclasses import dataclass
from typing import Protocol

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import capture_content_enabled, get_meter, get_tracer

_tracer = get_tracer("llm")
_meter = get_meter("llm")
_token_usage = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_TOKEN_USAGE, unit="{token}",
    description="Number of tokens used in the GenAI request/response")
_op_duration = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_OPERATION_DURATION, unit="s",
    description="GenAI client operation duration")


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str


def _record_genai_metrics(*, provider: str, model: str, resp: "LLMResponse", duration_s: float):
    base = {
        A.GEN_AI_OPERATION_NAME: "chat",
        A.GEN_AI_PROVIDER_NAME: provider,
        A.GEN_AI_REQUEST_MODEL: model,
    }
    _op_duration.record(duration_s, base)
    _token_usage.record(resp.input_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "input"})
    _token_usage.record(resp.output_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "output"})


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
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            resp = LLMResponse(self._reply, model, self._in, self._out, self._fin)
            _set_genai_attrs(span, provider="fake", model=model, system=system,
                             prompt=prompt, resp=resp)
            _record_genai_metrics(provider="fake", model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


class AnthropicLLMClient:
    def __init__(self, client=None, max_tokens: int = 512):
        import anthropic
        self._client = client or anthropic.AsyncAnthropic()
        self._max_tokens = max_tokens

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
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
            _record_genai_metrics(provider="anthropic", model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


class GatewayLLMClient:
    """LLMClient that talks to an OpenAI-compatible endpoint (Kong AI Gateway route).

    The gateway injects the real provider key, so `api_key` is a placeholder.
    `provider` is the underlying provider name used for the gen_ai.provider.name span attribute.
    """

    def __init__(self, base_url: str, provider: str, api_key: str = "unused", client=None,
                 max_tokens: int = 512):
        self._provider = provider
        self._max_tokens = max_tokens
        if client is not None:
            self._client = client
        else:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            # max_tokens is optional for OpenAI but REQUIRED by Anthropic; the gateway
            # forwards it verbatim, so always send it to keep both providers happy.
            completion = await self._client.chat.completions.create(
                model=model,
                max_tokens=self._max_tokens,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            )
            choice = completion.choices[0]
            resp = LLMResponse(
                text=choice.message.content or "",
                model=completion.model,
                input_tokens=completion.usage.prompt_tokens,
                output_tokens=completion.usage.completion_tokens,
                finish_reason=choice.finish_reason or "stop",
            )
            _set_genai_attrs(span, provider=self._provider, model=model,
                             system=system, prompt=prompt, resp=resp)
            _record_genai_metrics(provider=self._provider, model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp


def gateway_llm_from_env() -> GatewayLLMClient:
    """Build a GatewayLLMClient from LLM_GATEWAY_URL + LLM_PROVIDER (both required)."""
    return GatewayLLMClient(
        base_url=os.environ["LLM_GATEWAY_URL"],
        provider=os.environ["LLM_PROVIDER"],
    )
