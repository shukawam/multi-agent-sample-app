# Phase 1 Verification Guide

## Overview

This document describes how to run the full end-to-end verification once an Anthropic API key is available, what to look for in Grafana/Tempo, and what was verified in the CI/local environment without a live LLM.

---

## Full E2E Verification (requires ANTHROPIC_API_KEY)

### Step 1 — Configure

```bash
cp infra/.env.example infra/.env
# Edit infra/.env and set a real key:
#   ANTHROPIC_API_KEY=sk-ant-...
```

### Step 2 — Build and start the stack

```bash
docker compose -f infra/docker-compose.yaml --env-file infra/.env up --build -d
```

Wait approximately 20–30 seconds for all services to become ready:

```bash
docker compose -f infra/docker-compose.yaml ps
```

All six services should show `Up` status: `lgtm`, `otel-collector`, `kb-mcp`, `tech-support-agent`, `triage-agent`, `frontend-api`.

### Step 3 — Send a test inquiry

```bash
bash scripts/send_inquiry.sh
```

Expected response:

```json
{"answer": "... password reset steps ..."}
```

### Step 4 — Tear down

```bash
docker compose -f infra/docker-compose.yaml down -v
```

---

## Grafana / Tempo Manual Trace Inspection

1. Open **http://localhost:3000** in a browser (Grafana is on port 3000).
2. Navigate to **Explore** (compass icon in the left sidebar).
3. Select **Tempo** as the data source.
4. Click **Search** and set the time range to "Last 5 minutes".
5. Find the trace rooted at **`POST /inquiries`** from service `frontend-api`.

### Expected span hierarchy (parent → child order)

```
POST /inquiries                     [frontend-api]
  └─ (A2A client span)              [frontend-api outbound HTTP]
       └─ (A2A server span)         [triage-agent inbound HTTP]
            └─ invoke_agent triage-agent   [triage-agent]
                 └─ chat <model>           [triage-agent, gen_ai.provider.name=anthropic, gen_ai.usage.*]
                      └─ (A2A client span) [triage-agent outbound HTTP]
                           └─ (A2A server span) [tech-support-agent inbound HTTP]
                                └─ invoke_agent tech-support-agent  [tech-support-agent]
                                     └─ execute_tool search_knowledge_base
                                     │    [mcp.method.name=tools/call]
                                     └─ chat <model>
                                          [gen_ai.provider.name=anthropic, gen_ai.usage.input_tokens, gen_ai.usage.output_tokens]
```

> **Note:** In Phase 1 the kb-mcp server intentionally emits no server-side span, so its absence as a separate trace node is expected — this is not a context-propagation bug; server-side `traceparent` extraction from MCP requests is planned for a later phase.

### Attributes to verify

| Span | Key attributes |
|------|---------------|
| `chat <model>` (both agents) | `gen_ai.provider.name=anthropic`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` |
| `execute_tool search_knowledge_base` | `mcp.method.name=tools/call` |
| All cross-service spans | Shared `traceId` (single distributed trace) |

---

## Verified in This Environment

The following was confirmed without an ANTHROPIC_API_KEY:

| Check | Result |
|-------|--------|
| `docker compose config` | Parsed and validated successfully |
| `docker compose build` | All 4 service images built successfully with `uv sync --frozen --no-dev` pinned to `uv.lock` |
| Telemetry backbone start | `lgtm` (healthy) and `otel-collector` containers started and stayed up |
| Probe span → collector → Tempo | A span named `probe-span` from service `verify-probe` was sent via OTLP/HTTP to `localhost:4318`, forwarded by the collector to lgtm, and confirmed in Tempo via `GET /api/search?tags=service.name%3Dverify-probe` returning `{"traces":[{"rootServiceName":"verify-probe","rootTraceName":"probe-span",...}]}` |
| Collector logs | No export errors; "Everything is ready" message; only a cosmetic deprecation warning for the `otlphttp` alias (functional, not a bug) |

### What remains manual (pending API key)

- The live LLM-driven end-to-end trace: `send_inquiry.sh` → frontend-api → triage-agent → tech-support-agent → kb-mcp → Anthropic API → response JSON.
- Visual Grafana trace inspection: verifying the full parent→child span hierarchy described above and confirming `gen_ai.*` and `mcp.*` attribute values on the appropriate spans.

---

## Image Tags Used

| Service | Image | Tag |
|---------|-------|-----|
| Grafana LGTM | `grafana/otel-lgtm` | `0.25.0` |
| OTel Collector | `otel/opentelemetry-collector-contrib` | `0.149.0` |
