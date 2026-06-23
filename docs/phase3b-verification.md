# Phase 3b Verification

## What Changed in Phase 3b

Phase 3b adds a **metrics pillar** alongside the trace pillar established in Phases 1–3a.
Two capabilities are new:

1. **GenAI client metrics via OTLP** — every `chat()` call in all three LLM clients
   (`AnthropicLLMClient`, `OpenAILLMClient`, `FakeLLMClient`) now records two OpenTelemetry
   instruments immediately after the call returns:
   - `gen_ai.client.token.usage` (histogram) — prompt and completion token counts with
     `gen_ai.token.type` label (`input` / `output`).
   - `gen_ai.client.operation.duration` (histogram) — wall-clock LLM call latency in seconds.
   These flow through the OTLP pipeline: agent → OTel Collector → LGTM Prometheus.

2. **Kong AI Gateway metrics into Prometheus via OTel Collector** — the Collector's
   `prometheus/kong` receiver scrapes `http://kong:8001/metrics` on a 15-second interval
   and pushes Kong's native metrics into the same Prometheus instance.  The `ai_llm_*`
   family (`ai_llm_tokens_total`, `ai_llm_cost_total`, `ai_llm_requests_total`,
   `ai_llm_provider_latency`) appears once real LLM traffic flows through Kong's AI proxy
   plugin.

3. **Two Grafana dashboards provisioned automatically** — the `lgtm` service mounts two
   JSON dashboard files and a provisioning YAML, so both dashboards appear in Grafana on
   first boot without any manual import.

---

## Actual Prometheus Metric Names

Prometheus mangles OTLP metric names: dots become underscores, units are appended.

### GenAI Client Metrics (from OTLP → OTel Collector → Prometheus)

| Metric family | Series |
|---|---|
| `gen_ai_client_token_usage` | `_bucket`, `_sum`, `_count` |
| `gen_ai_client_operation_duration_seconds` | `_bucket`, `_sum`, `_count` |

**Labels on GenAI metrics:**

| Label | Example values |
|---|---|
| `gen_ai_operation_name` | `chat` |
| `gen_ai_provider_name` | `anthropic`, `openai` |
| `gen_ai_request_model` | `claude-sonnet-4-6`, `gpt-4o-mini` |
| `gen_ai_token_type` | `input`, `output` (on token usage only) |
| `service_name` | `triage-agent`, `billing-agent`, … |
| `job` | `llm-o11y` |

### Kong Metrics (scraped by `prometheus/kong` receiver)

Present immediately after Kong starts:

```
kong_datastore_reachable
kong_memory_lua_shared_dict_bytes
kong_memory_lua_shared_dict_total_bytes
kong_memory_workers_lua_vms_bytes
kong_nginx_connections_total
kong_nginx_metric_errors_total
kong_nginx_requests_total
kong_nginx_timers
kong_node_info
```

Present once LLM traffic flows through Kong's AI proxy plugin (`ai_llm_*` family):

```
ai_llm_tokens_total
ai_llm_cost_total
ai_llm_requests_total
ai_llm_provider_latency
```

---

## Example PromQL Queries

These are the exact expressions used in the provisioned dashboards.

### GenAI Client Metrics Dashboard

```promql
# Token throughput by model and type (tokens/s)
sum by (gen_ai_request_model, gen_ai_token_type) (
  rate(gen_ai_client_token_usage_sum[$__rate_interval])
)

# Operation latency p95 by model
histogram_quantile(0.95,
  sum by (le, gen_ai_request_model) (
    rate(gen_ai_client_operation_duration_seconds_bucket[$__rate_interval])
  )
)

# LLM call rate by provider (calls/s)
sum by (gen_ai_provider_name) (
  rate(gen_ai_client_operation_duration_seconds_count[$__rate_interval])
)

# Total tokens consumed in the time window
sum by (gen_ai_request_model, gen_ai_token_type) (
  increase(gen_ai_client_token_usage_sum[$__range])
)
```

### Kong AI Gateway Dashboard

```promql
# Kong request rate
sum by (service) (rate(kong_nginx_requests_total[$__rate_interval]))

# Kong connections by state
sum by (state) (kong_nginx_connections_total)

# AI token throughput by provider and model (requires live AI traffic)
sum by (ai_provider, ai_model) (rate(ai_llm_tokens_total[$__rate_interval]))

# AI cost rate by provider (requires live AI traffic)
sum by (ai_provider) (rate(ai_llm_cost_total[$__rate_interval]))

# AI request rate by provider and model (requires live AI traffic)
sum by (ai_provider, ai_model) (rate(ai_llm_requests_total[$__rate_interval]))

# AI provider latency p95 — histogram form assumed; confirm metric type on first traffic
histogram_quantile(0.95,
  sum by (le, ai_provider) (
    rate(ai_llm_provider_latency_bucket[$__rate_interval])
  )
)
```

> **Note on the `ai_llm_*` names (unverified until traffic flows):** the Kong
> AI metric names/labels above are best-effort and must be confirmed against
> Kong 3.9's actual output. In particular Kong's `prometheus` plugin is likely
> to emit provider latency as `ai_llm_provider_latency_ms_bucket` (a histogram
> in **milliseconds**, note the `_ms` suffix), and the labels may include
> `workspace`/`route` alongside `ai_provider`/`ai_model`. When traffic first
> flows, run `curl -s http://localhost:8001/metrics | grep ai_llm` and adjust:
> the metric name (`_ms`), the panel unit (ms vs s), the `by (...)` labels, and
> — if latency turns out to be a gauge rather than a histogram — switch the
> query to `avg by (ai_provider) (ai_llm_provider_latency...)`.

---

## Running the Stack

### Base stack (GenAI metrics + Kong metrics + Grafana dashboards)

```bash
docker compose up --build -d
```

Open Grafana at **http://localhost:3000** → Dashboards:
- **"GenAI Client Metrics"** (uid `genai-client-metrics`) — token usage, operation
  latency, call rate per model and provider.
- **"Kong AI Gateway"** (uid `kong-ai-gateway`) — Kong request/connection metrics plus
  stub panels for `ai_llm_*` (show "No data" until AI traffic flows).

### With Langfuse (Phase 3a trace fan-out)

```bash
docker compose --profile langfuse up --build -d
```

This adds the Langfuse stack (web, worker, Postgres, ClickHouse, Redis, MinIO).
Grafana and Prometheus are unchanged.

---

## Service / Port Map (Phase 3b base stack additions)

No new containers in Phase 3b. The `lgtm` container now exposes both trace and metric
data from the same Prometheus storage.

| UI | URL | Notes |
|---|---|---|
| Grafana | http://localhost:3000 | Two new dashboards auto-provisioned |
| Prometheus (inside lgtm) | — | Accessible via Grafana → Explore → Prometheus |
| Kong Admin API | http://localhost:8001 | `/metrics` scraped every 15 s |

See `docs/phase3a-verification.md` for the full port map including Langfuse.

---

## Grafana Dashboard Provisioning

Dashboards are provisioned by two volume mounts on the `lgtm` service in `compose.yaml`:

```yaml
volumes:
  - "./config/grafana/dashboards:/config/grafana/dashboards:ro"
  - "./config/grafana/provisioning/dashboards/dashboards.yaml:/otel-lgtm/grafana/conf/provisioning/dashboards/llm-o11y.yaml:ro"
```

The provisioning YAML points at `/config/grafana/dashboards` (container path).
The `grafana/otel-lgtm:0.25.0` image reads provisioning from
`/otel-lgtm/grafana/conf/provisioning/dashboards/`.

Grafana search API confirmed both dashboards are loaded:

```
GET http://localhost:3000/api/search?query=GenAI
→ [{"uid":"genai-client-metrics","title":"GenAI Client Metrics", ...}]

GET http://localhost:3000/api/search?query=Kong
→ [{"uid":"kong-ai-gateway","title":"Kong AI Gateway", ...}]
```

---

## Two Pillars: Spans vs Metrics

Phase 3b completes the two-pillar observability picture on a single shared
instrumentation foundation.

```
LLM chat() call
      │
      ├─ OTel Span ──────────────────────────────────────────────────────────
      │    attributes: gen_ai.request.model, gen_ai.usage.input_tokens, …   │
      │    → OTLP traces → OTel Collector                                    │
      │           ├── otlp_http/lgtm   → Tempo (Grafana)  ← Phase 1/2/3a   │
      │           └── otlp_http/langfuse → Langfuse        ← Phase 3a       │
      │                                                                       │
      └─ OTel Histogram ─────────────────────────────────────────────────────
           gen_ai.client.token.usage, gen_ai.client.operation.duration       │
           → OTLP metrics → OTel Collector                                   │
                    └── prometheus exporter → Prometheus (in lgtm)           │
                               → Grafana dashboards            ← Phase 3b   │
```

**Spans** (Tempo / Langfuse) answer: *what happened and when?* — request flow,
latency attribution, error root cause, per-request token details.

**Metrics** (Prometheus / Grafana) answer: *how is the system behaving over time?* —
token throughput, p95 latency trends, call rate, cost accumulation.

Both signals come from the same `chat()` instrumentation code with zero duplication.

---

## Verified in This Environment

| Check | Result |
|---|---|
| `uv run pytest -q` | **31 passed** (1.16 s) |
| `uv run ruff check .` | **All checks passed!** |
| `docker compose config` | **OK** (warnings: API keys not set — expected without `.env`) |
| Kong metrics in Prometheus | `kong_nginx_*`, `kong_memory_*` present after Kong starts |
| GenAI metrics in Prometheus | Probe's `gen_ai_client_token_usage_*` and `gen_ai_client_operation_duration_seconds_*` confirmed in Prometheus |
| Dashboard "GenAI Client Metrics" | Returned by Grafana search API (uid `genai-client-metrics`) — provisioning confirmed |
| Dashboard "Kong AI Gateway" | Returned by Grafana search API (uid `kong-ai-gateway`) — provisioning confirmed |

**Not verified here (no LLM provider keys):**

- `ai_llm_*` metrics in Prometheus — require real LLM traffic through Kong's AI proxy plugin.
- Non-zero token counts and latency values in the GenAI dashboard panels.
- The Kong AI Gateway dashboard panels for `ai_llm_*` will show "No data" until
  provider keys are set and traffic flows through Kong.
- `ai_llm_provider_latency` metric type (histogram vs gauge) — the Kong dashboard
  currently assumes histogram (`_bucket` / `_sum` / `_count`). Verify with
  `curl -s http://localhost:8001/metrics | grep ai_llm_provider_latency` and adjust the
  PromQL if it turns out to be a gauge.

Unit tests use `FakeLLMClient` and a `MetricReader` that captures histograms in-process;
no live LLM call or Kong AI proxy is exercised.
