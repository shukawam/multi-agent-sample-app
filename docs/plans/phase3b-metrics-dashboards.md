# Phase 3b: Metrics + Dashboards — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the metrics half of observability: emit OTel GenAI client metrics from our LLM calls (`gen_ai.client.token.usage`, `gen_ai.client.operation.duration`), scrape Kong's `ai_llm_*` gateway metrics through the OTel Collector, and provision Grafana dashboards so tokens / latency / cost are visible per model & provider.

**Architecture:** The OTel Collector stays the single hub. (1) Our services gain a MeterProvider (OTLP/HTTP metric export, already wired endpoint) and the shared LLM layer records the two GenAI metrics on every `chat` — they flow via the existing metrics pipeline to the LGTM Prometheus. (2) The Collector gains a `prometheus` receiver that scrapes Kong's `/metrics` (the `prometheus` plugin with `ai_metrics: true`, enabled in Phase 2b) and feeds the same metrics pipeline — so `ai_llm_*` land in Prometheus without reconfiguring LGTM. (3) Grafana dashboards (GenAI client + Kong AI gateway) are provisioned into the `grafana/otel-lgtm` Grafana.

**Tech Stack:** No new deps (`opentelemetry-sdk` metrics + `opentelemetry-exporter-otlp-proto-http` already present). OTel Collector `prometheus` receiver (contrib, already used). Grafana provisioning.

## Global Constraints

- The Collector stays the single hub: GenAI metrics arrive via OTLP from the apps; Kong metrics arrive via the Collector's `prometheus` receiver. Do NOT point Grafana/Prometheus to scrape the apps directly.
- OTel metric/attribute names referenced via constants in `services/_shared/obs/attributes.py` (no inline literals). GenAI semconv names: metric `gen_ai.client.token.usage` (unit `{token}`), `gen_ai.client.operation.duration` (unit `s`); attribute `gen_ai.token.type` (values `input`/`output`); plus existing `gen_ai.operation.name`/`gen_ai.provider.name`/`gen_ai.request.model`.
- Metrics must be emitted by the SHARED LLM layer so all three clients (`FakeLLMClient`, `AnthropicLLMClient`, `GatewayLLMClient`) record identically — same pattern as `_set_genai_attrs`.
- TDD for the instrumentation (Task 1): assert metrics are recorded via an in-memory metric reader (shared conftest fixture), no network. Other tasks are infra/config — validate live.
- **Prometheus metric-name munging is real:** OTLP→Prometheus rewrites `gen_ai.client.token.usage` → `gen_ai_client_token_usage_*` (dots→underscores, histogram `_bucket`/`_sum`/`_count`, possible unit suffix). **Derive all PromQL from the ACTUAL names observed in the LGTM Prometheus after a probe** — do not assume.
- **Image-specific risk (validate live):** Kong's exact `/metrics` endpoint/port, and the `grafana/otel-lgtm` dashboard-provisioning path. Verify empirically; if dashboard auto-provisioning into otel-lgtm is impractical, commit importable dashboard JSON under `config/grafana/dashboards/` + document import (no silent drop).
- No LLM API keys here: a probe validates the GenAI-metrics path; Kong `ai_llm_*` VALUES need real AI traffic (document), but the scrape wiring + `kong_*` base metrics are verifiable.
- `uv run pytest -q` and `uv run ruff check .` green. Reviews follow the `review-claude-implementation` skill (Japanese, findings-first). compose changes → `docker compose config`.
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`. Phase 3c (Phoenix contrast) is separate.

## File Structure

```
services/_shared/obs/attributes.py    # MODIFY: + metric-name + token-type constants
services/_shared/obs/telemetry.py     # MODIFY: + MeterProvider/OTLP metric export + get_meter()
services/_shared/obs/telemetry_test.py# MODIFY: + meter init test
services/_shared/llm.py               # MODIFY: record the two GenAI metrics in every chat()
services/_shared/llm_test.py          # MODIFY: + metric-recording tests
conftest.py                           # MODIFY: + shared metric_reader fixture
config/otel-collector/config.yaml     # MODIFY: + prometheus/kong receiver in metrics pipeline
config/grafana/dashboards/*.json      # NEW: GenAI + Kong AI dashboards
config/grafana/provisioning/...       # NEW (if feasible): dashboard provider config
compose.yaml                          # MODIFY: mount dashboards into lgtm Grafana
docs/phase3b-verification.md          # NEW
```

---

### Task 1: GenAI client metrics (shared meter + LLM instrumentation)

**Files:**
- Modify: `services/_shared/obs/attributes.py`, `services/_shared/obs/telemetry.py`, `services/_shared/obs/telemetry_test.py`
- Modify: `services/_shared/llm.py`, `services/_shared/llm_test.py`
- Modify: `conftest.py`

**Interfaces:**
- Produces: `telemetry.get_meter(name)`; `init_telemetry` also installs a `MeterProvider` (OTLP/HTTP `{endpoint}/v1/metrics`). `attributes` gains `GEN_AI_TOKEN_TYPE="gen_ai.token.type"`, `METRIC_GEN_AI_CLIENT_TOKEN_USAGE="gen_ai.client.token.usage"`, `METRIC_GEN_AI_CLIENT_OPERATION_DURATION="gen_ai.client.operation.duration"`. `llm` records both metrics on every `chat()`. conftest exposes a `metric_reader` fixture (global `MeterProvider` + `InMemoryMetricReader`).

- [ ] **Step 1: Add constants**

In `services/_shared/obs/attributes.py` append:
```python
GEN_AI_TOKEN_TYPE = "gen_ai.token.type"
METRIC_GEN_AI_CLIENT_TOKEN_USAGE = "gen_ai.client.token.usage"
METRIC_GEN_AI_CLIENT_OPERATION_DURATION = "gen_ai.client.operation.duration"
```

- [ ] **Step 2: Add the metric_reader fixture to root `conftest.py`**

Append (keep the existing span_exporter setup):
```python
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader

_METRIC_READER = InMemoryMetricReader()
metrics.set_meter_provider(MeterProvider(metric_readers=[_METRIC_READER]))


@pytest.fixture
def metric_reader():
    """Shared in-memory metric reader (global MeterProvider set once)."""
    return _METRIC_READER
```

- [ ] **Step 3: Write the failing tests**

In `services/_shared/obs/telemetry_test.py` add:
```python
def test_get_meter_returns_meter():
    from services._shared.obs import telemetry
    meter = telemetry.get_meter("t")
    hist = meter.create_histogram("x")
    assert hist is not None
```
In `services/_shared/llm_test.py` add:
```python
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
```

- [ ] **Step 4: Run tests to verify they fail**

Run: `uv run pytest services/_shared/obs/telemetry_test.py services/_shared/llm_test.py -v`
Expected: FAIL (`get_meter` missing / metrics not recorded).

- [ ] **Step 5: Add meter setup to `telemetry.py`**

Add imports + extend `init_telemetry` and add `get_meter`:
```python
from opentelemetry import metrics
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
```
Inside `init_telemetry`, after the tracer setup and before setting `_initialized = True`:
```python
    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics"))
    metrics.set_meter_provider(
        MeterProvider(resource=Resource.create({"service.name": service_name}),
                      metric_readers=[metric_reader]))
```
And add:
```python
def get_meter(name: str):
    return metrics.get_meter(name)
```

- [ ] **Step 6: Record metrics in `llm.py`**

Add near the top (after `_tracer`):
```python
import time
from services._shared.obs.telemetry import get_meter

_meter = get_meter("llm")
_token_usage = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_TOKEN_USAGE, unit="{token}",
    description="Number of tokens used in the GenAI request/response")
_op_duration = _meter.create_histogram(
    A.METRIC_GEN_AI_CLIENT_OPERATION_DURATION, unit="s",
    description="GenAI client operation duration")


def _record_genai_metrics(*, provider: str, model: str, resp: "LLMResponse", duration_s: float):
    base = {
        A.GEN_AI_OPERATION_NAME: "chat",
        A.GEN_AI_PROVIDER_NAME: provider,
        A.GEN_AI_REQUEST_MODEL: model,
    }
    _op_duration.record(duration_s, base)
    _token_usage.record(resp.input_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "input"})
    _token_usage.record(resp.output_tokens, {**base, A.GEN_AI_TOKEN_TYPE: "output"})
```
Then in EACH of the three `chat` methods, time the call and record. Pattern (FakeLLMClient shown; apply the same to AnthropicLLMClient and GatewayLLMClient — wrap from just before producing the response to just after, then record before returning):
```python
    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        start = time.monotonic()
        with _tracer.start_as_current_span(f"chat {model}") as span:
            resp = LLMResponse(self._reply, model, self._in, self._out, self._fin)
            _set_genai_attrs(span, provider="fake", model=model, system=system,
                             prompt=prompt, resp=resp)
            _record_genai_metrics(provider="fake", model=model, resp=resp,
                                  duration_s=time.monotonic() - start)
            return resp
```
For `AnthropicLLMClient` use `provider="anthropic"`; for `GatewayLLMClient` use `provider=self._provider`. Record inside the span context, after `_set_genai_attrs`, timing the whole operation (include the network/LLM call).

- [ ] **Step 7: Run tests to verify they pass**

Run: `uv run pytest services/_shared/obs/telemetry_test.py services/_shared/llm_test.py -v`
Expected: pass. Then full suite `uv run pytest -q` (existing tests unaffected — FakeLLMClient now also records metrics, no assertions broken) and `uv run ruff check .`.

- [ ] **Step 8: Commit**

```bash
git add services/_shared conftest.py
git commit -m "feat(obs): emit GenAI client metrics (token.usage, operation.duration) from LLM layer"
```

---

### Task 2: Collector scrapes Kong `/metrics`

**Files:**
- Modify: `config/otel-collector/config.yaml`

**Interfaces:**
- Consumes: Kong (base service from Phase 2b) with the `prometheus` plugin (`ai_metrics: true`).
- Produces: the Collector scrapes Kong's `/metrics` and feeds the `metrics` pipeline, so `kong_*` (and `ai_llm_*` when AI traffic flows) reach the LGTM Prometheus alongside the OTLP GenAI metrics.

- [ ] **Step 1: Confirm Kong's metrics endpoint (live)**

Run:
```bash
docker compose up -d kong otel-collector lgtm
sleep 15
docker compose exec kong curl -s http://localhost:8001/metrics | head -20
```
Expected: Prometheus-format output (`kong_*` metrics). Record the exact endpoint that works (`:8001/metrics` admin, or status `:8100/metrics` if the plugin serves there). Use that target below.

- [ ] **Step 2: Add the `prometheus/kong` receiver + wire the metrics pipeline**

Edit `config/otel-collector/config.yaml`:
```yaml
receivers:
  otlp:
    protocols:
      http: { endpoint: 0.0.0.0:4318 }
      grpc: { endpoint: 0.0.0.0:4317 }
  prometheus/kong:
    config:
      scrape_configs:
        - job_name: kong-ai-gateway
          scrape_interval: 15s
          metrics_path: /metrics
          static_configs:
            - targets: ['kong:8001']   # the endpoint confirmed in Step 1
```
And add the receiver to the metrics pipeline (keep otlp):
```yaml
    metrics:
      receivers: [otlp, prometheus/kong]
      processors: [batch]
      exporters: [otlp_http/lgtm]
```
(traces + logs pipelines unchanged.)

- [ ] **Step 3: Validate the scrape lands in Prometheus (live)**

Run:
```bash
docker compose up -d kong otel-collector lgtm
sleep 25
docker compose logs otel-collector | grep -iE "prometheus|scrape|error" | tail -20
# query the LGTM Prometheus for a kong metric (lgtm exposes Prometheus on :9090 inside the container):
docker compose exec lgtm curl -s 'http://localhost:9090/api/v1/query?query=kong_nginx_http_current_connections' | head -c 400; echo
docker compose down -v
```
Expected: collector logs show the kong scrape job healthy; the Prometheus query returns a non-empty `result`. (If the lgtm Prometheus port differs, find it — the otel-lgtm image runs Prometheus internally; confirm the port and use it.) `ai_llm_*` will be absent until real AI traffic flows — that is expected and documented in Task 4.

- [ ] **Step 4: Commit**

```bash
git add config/otel-collector/config.yaml
git commit -m "feat(collector): scrape Kong /metrics (ai_llm_*) into the metrics pipeline"
```

---

### Task 3: Grafana dashboards (GenAI client + Kong AI gateway)

**Files:**
- Create: `config/grafana/dashboards/genai-client.json`, `config/grafana/dashboards/kong-ai-gateway.json`
- Create (if feasible): `config/grafana/provisioning/dashboards/dashboards.yaml`
- Modify: `compose.yaml` (mount the dashboards/provisioning into the `lgtm` Grafana)

**Interfaces:**
- Produces: two Grafana dashboards visible in the LGTM Grafana, querying the Prometheus datasource for the GenAI + Kong metrics.

- [ ] **Step 1: Discover the ACTUAL Prometheus metric names (live)**

Bring up the stack + send a probe that records GenAI metrics, then list names:
```bash
docker compose up -d otel-collector lgtm kong
sleep 20
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 uv run python -c "
import asyncio, time
from services._shared.obs.telemetry import init_telemetry
from services._shared.llm import FakeLLMClient
init_telemetry('verify-metrics')
asyncio.run(FakeLLMClient(reply='hi', input_tokens=10, output_tokens=4).chat(model='claude-sonnet-4-6', system='s', prompt='p'))
time.sleep(12)  # let the periodic metric reader export
"
# list gen_ai + kong metric names as Prometheus sees them:
docker compose exec lgtm curl -s 'http://localhost:9090/api/v1/label/__name__/values' | tr ',' '\n' | grep -iE 'gen_ai|kong|ai_llm' 
docker compose down -v
```
Record the exact names (e.g. `gen_ai_client_token_usage_...`, `gen_ai_client_operation_duration_...`, `kong_*`, `ai_llm_*`). Build the dashboard PromQL from THESE names.

- [ ] **Step 2: Author the two dashboards**

Create minimal but valid Grafana dashboard JSON (schemaVersion compatible with the otel-lgtm Grafana; `datasource` = the Prometheus datasource). Build the queries from Step 1's real names. Target panels:

`genai-client.json` ("GenAI Client Metrics"):
- Token usage rate by model & type: `sum by (gen_ai_request_model, gen_ai_token_type) (rate(<gen_ai_client_token_usage_sum_or_count>[5m]))` (use the actual exported series).
- Operation duration p95 by model: `histogram_quantile(0.95, sum by (le, gen_ai_request_model) (rate(<gen_ai_client_operation_duration_bucket>[5m])))`.
- Calls by provider: `sum by (gen_ai_provider_name) (rate(<...duration_count>[5m]))`.

`kong-ai-gateway.json` ("Kong AI Gateway"):
- Tokens by provider/model: `sum by (ai_provider, ai_model) (rate(ai_llm_tokens_total[5m]))`.
- Cost: `sum by (ai_provider) (rate(ai_llm_cost_total[5m]))`.
- Requests + provider latency: `rate(ai_llm_requests_total[5m])`, `ai_llm_provider_latency` (use the actual exported metric/labels).

Include a short panel note in each that `ai_llm_*` / token panels populate once LLM traffic flows.

- [ ] **Step 3: Provision into the lgtm Grafana**

Discover the otel-lgtm Grafana provisioning paths (live): `docker compose exec lgtm sh -c 'ls /otel-lgtm/grafana/conf/provisioning/dashboards 2>/dev/null; grep -i provisioning /otel-lgtm/grafana/conf/*.ini 2>/dev/null'` (adjust to the image layout). Then in `compose.yaml`, mount:
```yaml
      - "./config/grafana/dashboards:/otel-lgtm/grafana/conf/provisioning/dashboards-json:ro"
      - "./config/grafana/provisioning/dashboards/dashboards.yaml:/otel-lgtm/grafana/conf/provisioning/dashboards/llm-o11y.yaml:ro"
```
with `config/grafana/provisioning/dashboards/dashboards.yaml`:
```yaml
apiVersion: 1
providers:
  - name: llm-o11y
    type: file
    options:
      path: /otel-lgtm/grafana/conf/provisioning/dashboards-json
```
(Adjust the in-container paths to the actual otel-lgtm layout found above.)

- [ ] **Step 4: Validate dashboards load (live)**

Run:
```bash
docker compose up -d lgtm otel-collector kong
sleep 20
curl -s http://localhost:3000/api/search?query=GenAI | head -c 400; echo
curl -s http://localhost:3000/api/search?query=Kong | head -c 400; echo
docker compose down -v
```
Expected: the search API returns the two provisioned dashboards. If auto-provisioning into otel-lgtm proves impractical, keep the JSON under `config/grafana/dashboards/`, DROP the compose mount, and document manual import (Grafana → Dashboards → Import) in Task 4 — state clearly that provisioning was not feasible (no silent drop).

- [ ] **Step 5: Commit**

```bash
git add config/grafana compose.yaml
git commit -m "feat(grafana): GenAI client + Kong AI gateway dashboards (provisioned into LGTM)"
```

---

### Task 4: Verification doc + final validation

**Files:**
- Create: `docs/phase3b-verification.md`

- [ ] **Step 1: Write `docs/phase3b-verification.md`**

Cover:
- **What's new:** GenAI client metrics (`gen_ai.client.token.usage`, `gen_ai.client.operation.duration`) emitted by every LLM call → OTLP → Collector → LGTM Prometheus; Kong `ai_llm_*` scraped by the Collector's `prometheus/kong` receiver; two Grafana dashboards.
- **The actual Prometheus metric names** (from Task 3 Step 1) and example PromQL.
- **Run:** `docker compose up --build -d`; Grafana `http://localhost:3000` → the two dashboards. (Add `--profile langfuse` for the Langfuse trace view from 3a.)
- **Verified in this environment:** Task 1 metric tests pass; the Collector scrapes Kong (`kong_*` present in Prometheus); a probe's GenAI metrics appear in Prometheus; dashboards load (or: provisioning not feasible → manual-import documented). **Not verified (no LLM keys):** `ai_llm_*` and real token/cost values need live AI traffic through Kong.
- Cross-reference: spans (Tempo/Langfuse, Phases 1/2/3a) vs metrics (Prometheus, this phase) — the two pillars on the same instrumentation.

- [ ] **Step 2: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass, ruff clean, compose valid.

- [ ] **Step 3: Commit**

```bash
git add docs/phase3b-verification.md
git commit -m "docs(phase3b): metrics + dashboards verification (GenAI metrics, Kong scrape, Grafana)"
```

---

## Self-Review

**Spec coverage (Phase 3b):**
- GenAI client metrics emitted + exported → Task 1. ✓
- Kong `ai_llm_*` into Prometheus via the Collector → Task 2. ✓
- Grafana dashboards → Task 3. ✓
- Verification + honesty about traffic-dependent `ai_llm_*` → Task 4. ✓
- Out of scope: Phoenix/OpenInference contrast (Phase 3c).

**Placeholder scan:** Task 1 ships complete code. Tasks 2–3 intentionally derive exact targets/metric-names/provisioning-paths from LIVE discovery (Kong endpoint, Prometheus munged names, otel-lgtm layout) — these are concrete "discover-then-apply-then-verify" steps, not deferred work, because hard-coding them blind would be wrong.

**Type consistency:** `get_meter`, `_record_genai_metrics(provider, model, resp, duration_s)`, and the metric/attribute constants are used identically across `telemetry.py`/`llm.py`/tests. The three `chat` methods all call `_record_genai_metrics` with the same shape. PromQL in dashboards uses the names discovered in Task 3 Step 1 (single source of truth).

## Notes for the executor

- **Biggest correctness trap = Prometheus metric-name munging.** Don't write dashboard PromQL until Task 3 Step 1 shows the real `__name__` values; OTLP histograms become `_bucket`/`_sum`/`_count` and units may add suffixes.
- The module-level meter/instruments in `llm.py` are created from a proxy meter at import; the conftest sets the global `MeterProvider` at import so they bind correctly — same pattern as the tracer/`span_exporter`. Don't create a `MeterProvider` inside tests.
- Two image-specific unknowns (Kong `/metrics` endpoint, otel-lgtm Grafana provisioning path) — resolve them live and record what worked; fall back to documented manual dashboard import if provisioning fights the image.
- No app/agent behavior changes beyond metric emission; if `uv run pytest` count drops, investigate (a test was lost).
