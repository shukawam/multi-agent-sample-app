# Phase 2b Verification

## What Changed in Phase 2b

All LLM calls now route through a Kong AI Gateway (`kong:3.9`, OSS `ai-proxy` plugin, DB-less
mode) instead of hitting provider APIs directly from each agent. Agents hold no provider keys;
keys are injected into the Kong container via env-vault refs. Per-role routing sends triage and
escalation traffic to OpenAI and specialist traffic to Anthropic.

---

## Service / Port Map

| Service            | Internal port | Exposed port | Role                                        |
|--------------------|---------------|--------------|---------------------------------------------|
| kong               | 8000 (proxy)  | — (not published) | Kong AI Gateway (OSS ai-proxy, DB-less) |
|                    | 8001 (admin)  | —            | Kong admin / status (prometheus metrics)    |
| lgtm               | 3000 / 3200   | 3000 / 3200  | Grafana UI / Tempo HTTP API                 |
| otel-collector     | 4318          | 4318         | OTLP HTTP ingest → lgtm                     |
| kb-mcp             | 8000          | —            | Knowledge-base MCP server                   |
| billing-mcp        | 8001          | —            | Billing MCP server                          |
| orders-mcp         | 8002          | —            | Orders MCP server                           |
| ticket-mcp         | 8003          | —            | Ticket MCP server                           |
| tech-support-agent | 9002          | —            | Tech-support specialist A2A                 |
| billing-agent      | 9003          | —            | Billing specialist A2A                      |
| returns-agent      | 9004          | —            | Returns specialist A2A                      |
| escalation-agent   | 9005          | —            | Escalation + ticket agent                   |
| triage-agent       | 9001          | —            | Routing hub                                 |
| frontend-api       | 9000          | 9000         | Public HTTP entry point                     |

Kong's proxy port (8000) is intentionally not published to the host — a separate Kong owns
host `:8000`. All agent containers reach it at `http://kong:8000` over `llm-o11y-network`.

---

## Per-Role Provider Routing

| Agent              | Kong route       | URL                              | Provider  | Model              |
|--------------------|------------------|----------------------------------|-----------|--------------------|
| triage-agent       | `/v1/openai`     | `http://kong:8000/v1/openai`     | OpenAI    | `gpt-4o-mini`      |
| escalation-agent   | `/v1/openai`     | `http://kong:8000/v1/openai`     | OpenAI    | `gpt-4o-mini`      |
| tech-support-agent | `/v1/anthropic`  | `http://kong:8000/v1/anthropic`  | Anthropic | `claude-sonnet-4-6`|
| billing-agent      | `/v1/anthropic`  | `http://kong:8000/v1/anthropic`  | Anthropic | `claude-sonnet-4-6`|
| returns-agent      | `/v1/anthropic`  | `http://kong:8000/v1/anthropic`  | Anthropic | `claude-sonnet-4-6`|

Provider selection is set per container via `LLM_GATEWAY_URL` and `LLM_PROVIDER` env vars in
`compose.yaml`. Each agent calls `gateway_llm_from_env()` which reads these vars and constructs
a `GatewayLLMClient`; agents hold no provider API keys.

---

## New in the Trace: Gateway Span

Kong's `opentelemetry` plugin propagates the incoming W3C `traceparent` header from the agent
request, so the gateway hop appears as a **child span of the `chat <model>` span** rather than
a separate trace. The expected span hierarchy for the returns-agent escalation path is:

```
POST /inquiries
  └── A2A invoke_agent triage-agent
        └── chat gpt-4o-mini                    ← triage LLM call
              └── (kong-ai-gateway span)         ← Kong opentelemetry plugin
              └── A2A invoke_agent returns-agent
                    └── execute_tool lookup_order
                    └── A2A invoke_agent escalation-agent
                          └── chat gpt-4o-mini   ← escalation LLM call
                                └── (kong-ai-gateway span)
```

For a specialist path (e.g. tech-support):

```
POST /inquiries
  └── A2A invoke_agent triage-agent
        └── chat gpt-4o-mini
              └── (kong-ai-gateway span)
              └── A2A invoke_agent tech-support-agent
                    └── chat claude-sonnet-4-6   ← Anthropic call
                          └── (kong-ai-gateway span)
                          └── execute_tool search_knowledge_base
```

Kong's opentelemetry plugin is configured globally in `config/kong/kong.yml`:

```yaml
plugins:
  - name: opentelemetry
    config:
      traces_endpoint: http://otel-collector:4318/v1/traces
      resource_attributes:
        service.name: kong-ai-gateway
```

Kong-side tracing is enabled via `KONG_TRACING_INSTRUMENTATIONS=all` and
`KONG_TRACING_SAMPLING_RATE=1.0` in `compose.yaml`.

---

## Metrics: ai_llm_* via Kong Prometheus Plugin

The `prometheus` plugin (enabled globally with `ai_metrics: true`) exposes token, cost, and
request counters on Kong's admin/status endpoint. These metrics are **not yet scraped into the
LGTM Prometheus stack** — that is Phase 3 work.

Key metrics (available at `http://kong:8001/metrics` inside the compose network):

| Metric                  | Labels                                  | Description                        |
|-------------------------|-----------------------------------------|------------------------------------|
| `ai_llm_tokens_total`   | `ai_provider`, `ai_model`, `token_type` | Cumulative token usage             |
| `ai_llm_cost_total`     | `ai_provider`, `ai_model`               | Cumulative estimated cost          |
| `ai_llm_requests_total` | `ai_provider`, `ai_model`, `status`     | Cumulative request count           |

Example query inside a running compose stack:
```bash
curl -s http://localhost:8001/metrics | grep ai_llm
```

(Kong admin port 8001 is also not host-published; adapt with `docker exec` or `docker compose
exec kong curl http://localhost:8001/metrics`.)

---

## Full Live Run (Requires ANTHROPIC_API_KEY + OPENAI_API_KEY)

1. Add both keys to `.env`:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   OPENAI_API_KEY=sk-...
   ```

2. Start the stack:
   ```bash
   docker compose up --build -d
   ```

3. Wait for Kong to report healthy, then send a test inquiry:
   ```bash
   bash scripts/send_inquiry.sh
   ```
   Or send individual requests:
   ```bash
   # Tech-support (Anthropic path)
   curl -s -X POST http://localhost:9000/inquiries \
     -H "Content-Type: application/json" \
     -d '{"text": "My laptop screen is flickering after the latest update"}'

   # Billing (Anthropic path)
   curl -s -X POST http://localhost:9000/inquiries \
     -H "Content-Type: application/json" \
     -d '{"text": "Can you show me all invoices for my account?"}'

   # Returns with escalation (OpenAI escalation path)
   curl -s -X POST http://localhost:9000/inquiries \
     -H "Content-Type: application/json" \
     -d '{"text": "I need a refund for order ord-does-not-exist"}'
   ```

4. In Grafana/Tempo (http://localhost:3000):
   - Open Explore → Tempo, search by service name `frontend-api` or `triage-agent`.
   - Expand the `chat gpt-4o-mini` or `chat claude-sonnet-4-6` span.
   - Confirm a child span from `kong-ai-gateway` is present inside it.
   - On triage-agent and escalation-agent spans, confirm attribute
     `gen_ai.provider.name=openai`.
   - On tech-support-agent, billing-agent, returns-agent spans, confirm
     `gen_ai.provider.name=anthropic`.

5. Check Kong metrics:
   ```bash
   docker compose exec kong curl -s http://localhost:8001/metrics | grep ai_llm
   ```
   Expect non-zero values for `ai_llm_tokens_total` and `ai_llm_requests_total`.

---

## Verified in This Environment

| Check                          | Result                                     |
|--------------------------------|--------------------------------------------|
| `uv run pytest -q`             | **29 tests passed** (3.72 s)               |
| `uv run ruff check .`          | **All checks passed!**                     |
| `docker compose config`        | **compose OK** (warnings: API keys not set — expected without .env) |
| Kong declarative config loads  | Routes `/v1/anthropic` + `/v1/openai` and plugins `ai-proxy`, `opentelemetry`, `prometheus` present in `config/kong/kong.yml`; validated in Task 2 |

**Not verified here (no provider keys):**

- Live multi-provider completions from agents through Kong.
- The `kong-ai-gateway` child span appearing in a real Tempo trace.
- Non-zero values for `ai_llm_tokens_total`, `ai_llm_cost_total`, `ai_llm_requests_total`.
- Actual `gen_ai.provider.name` attribute values on real spans.

Unit tests use `FakeLLMClient` and verify span names only; no live LLM call is exercised.
