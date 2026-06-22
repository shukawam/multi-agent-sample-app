# Ensures repo root is importable so `services...` packages resolve in tests.

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

# Install ONE global tracer provider at collection time so module-level ProxyTracers
# (e.g. services/_shared/llm.py's `_tracer`) delegate to it. set_tracer_provider only
# takes effect once per process, so tests must share this provider and clear between tests.
_SPAN_EXPORTER = InMemorySpanExporter()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(_SPAN_EXPORTER))
trace.set_tracer_provider(_provider)


@pytest.fixture
def span_exporter():
    """Per-test clean in-memory span exporter (shared global provider)."""
    _SPAN_EXPORTER.clear()
    return _SPAN_EXPORTER
