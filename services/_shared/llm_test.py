import pytest

from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A


async def test_fake_llm_returns_reply_and_emits_genai_span(span_exporter, monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    client = FakeLLMClient(reply="hello", input_tokens=12, output_tokens=3)

    resp = await client.chat(model="claude-x", system="be nice", prompt="hi")

    assert resp.text == "hello"
    assert resp.input_tokens == 12
    span = span_exporter.get_finished_spans()[0]
    assert span.name == "chat claude-x"
    assert span.attributes[A.GEN_AI_OPERATION_NAME] == "chat"
    assert span.attributes[A.GEN_AI_PROVIDER_NAME] == "fake"
    assert span.attributes[A.GEN_AI_USAGE_INPUT_TOKENS] == 12
    assert A.GEN_AI_INPUT_MESSAGES not in span.attributes  # content capture off by default


async def test_fake_llm_captures_content_when_enabled(span_exporter, monkeypatch):
    monkeypatch.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    client = FakeLLMClient(reply="hi")
    await client.chat(model="m", system="s", prompt="my test prompt")
    span = span_exporter.get_finished_spans()[0]
    input_messages_json = span.attributes[A.GEN_AI_INPUT_MESSAGES]
    assert input_messages_json  # attribute is present and non-empty
    assert "my test prompt" in input_messages_json  # prompt text appears in captured content
