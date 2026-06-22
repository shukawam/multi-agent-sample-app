from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry import trace

from services._shared.obs import telemetry, attributes


def test_attribute_constants_use_current_genai_names():
    assert attributes.GEN_AI_PROVIDER_NAME == "gen_ai.provider.name"
    assert not hasattr(attributes, "GEN_AI_SYSTEM")  # renamed away; must not exist


def test_get_tracer_emits_span_to_provider():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    tracer = telemetry.get_tracer("test")
    with tracer.start_as_current_span("unit"):
        pass

    spans = exporter.get_finished_spans()
    assert [s.name for s in spans] == ["unit"]


def test_capture_content_defaults_off(monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    assert telemetry.capture_content_enabled() is False
