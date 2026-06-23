
import types

from services._shared.llm import FakeLLMClient, GatewayLLMClient, gateway_llm_from_env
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


class _FakeCompletions:
    def __init__(self):
        self.last_kwargs = None

    async def create(self, *, model, messages, max_tokens=None):
        self.last_kwargs = {"model": model, "max_tokens": max_tokens}
        return types.SimpleNamespace(
            model="gpt-4o-mini",
            choices=[types.SimpleNamespace(
                message=types.SimpleNamespace(content="hi from gateway"),
                finish_reason="stop")],
            usage=types.SimpleNamespace(prompt_tokens=11, completion_tokens=4))


class _FakeOpenAI:
    def __init__(self):
        self.chat = types.SimpleNamespace(completions=_FakeCompletions())


async def test_gateway_llm_returns_response_and_emits_genai_span(span_exporter):
    fake = _FakeOpenAI()
    client = GatewayLLMClient(base_url="http://kong:8000/v1/openai",
                              provider="openai", client=fake, max_tokens=256)
    resp = await client.chat(model="gpt-4o-mini", system="s", prompt="p")
    # max_tokens must be forwarded — Anthropic requires it via the gateway.
    assert fake.chat.completions.last_kwargs["max_tokens"] == 256
    assert resp.text == "hi from gateway"
    assert resp.input_tokens == 11
    assert resp.output_tokens == 4
    assert resp.model == "gpt-4o-mini"
    assert resp.finish_reason == "stop"
    span = span_exporter.get_finished_spans()[0]
    assert span.name == "chat gpt-4o-mini"
    assert span.attributes[A.GEN_AI_PROVIDER_NAME] == "openai"
    assert span.attributes[A.GEN_AI_OPERATION_NAME] == "chat"


def test_gateway_llm_from_env_reads_url_and_provider(monkeypatch):
    monkeypatch.setenv("LLM_GATEWAY_URL", "http://kong:8000/v1/anthropic")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    client = gateway_llm_from_env()
    assert isinstance(client, GatewayLLMClient)
    assert client._provider == "anthropic"


def _find_metric(metric_reader, name):
    data = metric_reader.get_metrics_data()
    for rm in data.resource_metrics:
        for sm in rm.scope_metrics:
            for m in sm.metrics:
                if m.name == name:
                    return m
    return None


async def test_chat_records_token_usage_and_duration_metrics(metric_reader, span_exporter):
    await FakeLLMClient(reply="hi", input_tokens=12, output_tokens=3).chat(
        model="m", system="s", prompt="p")
    usage = _find_metric(metric_reader, A.METRIC_GEN_AI_CLIENT_TOKEN_USAGE)
    dur = _find_metric(metric_reader, A.METRIC_GEN_AI_CLIENT_OPERATION_DURATION)
    assert usage is not None and dur is not None
    token_types = {
        dp.attributes.get(A.GEN_AI_TOKEN_TYPE)
        for dp in usage.data.data_points
    }
    assert {"input", "output"} <= token_types
    # provider/model attributes present on the duration metric
    assert any(dp.attributes.get(A.GEN_AI_PROVIDER_NAME) == "fake"
               for dp in dur.data.data_points)
