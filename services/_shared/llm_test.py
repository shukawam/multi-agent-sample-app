import pytest
import opentelemetry.trace as trace_api
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import services._shared.llm as llm_module
from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A


def _reset_otel_provider():
    """Reset OpenTelemetry global provider state so tests can install a fresh one."""
    trace_api._TRACER_PROVIDER_SET_ONCE._done = False
    trace_api._TRACER_PROVIDER = None
    # Also clear the cached real tracer on the module-level proxy so it picks up the new provider
    if hasattr(llm_module._tracer, '_real_tracer'):
        llm_module._tracer._real_tracer = None


@pytest.fixture
def exporter():
    _reset_otel_provider()
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    trace.set_tracer_provider(provider)
    yield exp
    _reset_otel_provider()


async def test_fake_llm_returns_reply_and_emits_genai_span(exporter, monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    client = FakeLLMClient(reply="hello", input_tokens=12, output_tokens=3)

    resp = await client.chat(model="claude-x", system="be nice", prompt="hi")

    assert resp.text == "hello"
    assert resp.input_tokens == 12
    span = exporter.get_finished_spans()[0]
    assert span.name == "chat claude-x"
    assert span.attributes[A.GEN_AI_OPERATION_NAME] == "chat"
    assert span.attributes[A.GEN_AI_PROVIDER_NAME] == "fake"
    assert span.attributes[A.GEN_AI_USAGE_INPUT_TOKENS] == 12
    assert A.GEN_AI_INPUT_MESSAGES not in span.attributes  # content capture off by default


async def test_fake_llm_captures_content_when_enabled(exporter, monkeypatch):
    monkeypatch.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    client = FakeLLMClient(reply="hi")
    await client.chat(model="m", system="s", prompt="p")
    span = exporter.get_finished_spans()[0]
    assert span.attributes[A.GEN_AI_INPUT_MESSAGES]
