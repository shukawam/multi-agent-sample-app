from services._shared.obs import attributes, telemetry


def test_attribute_constants_use_current_genai_names():
    assert attributes.GEN_AI_PROVIDER_NAME == "gen_ai.provider.name"
    assert not hasattr(attributes, "GEN_AI_SYSTEM")  # renamed away; must not exist


def test_get_tracer_emits_span_to_provider(span_exporter):
    tracer = telemetry.get_tracer("test")
    with tracer.start_as_current_span("unit"):
        pass

    spans = span_exporter.get_finished_spans()
    assert [s.name for s in spans] == ["unit"]


def test_capture_content_defaults_off(monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    assert telemetry.capture_content_enabled() is False


def test_get_meter_returns_meter():
    from services._shared.obs import telemetry
    meter = telemetry.get_meter("t")
    hist = meter.create_histogram("x")
    assert hist is not None
