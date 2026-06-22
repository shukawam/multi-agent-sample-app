# Phase 2a Verification

## Service / Port Map

| Service            | Internal port | Exposed port | Role                              |
|--------------------|---------------|--------------|-----------------------------------|
| lgtm               | 3000 / 3200   | 3000 / 3200  | Grafana UI / Tempo HTTP API       |
| otel-collector     | 4318          | 4318         | OTLP HTTP ingest → lgtm           |
| kb-mcp             | 8000          | —            | Knowledge-base MCP server         |
| billing-mcp        | 8001          | —            | Billing MCP server (Phase 2a)     |
| orders-mcp         | 8002          | —            | Orders MCP server (Phase 2a)      |
| ticket-mcp         | 8003          | —            | Ticket MCP server (Phase 2a)      |
| tech-support-agent | 9002          | —            | Tech-support specialist A2A       |
| billing-agent      | 9003          | —            | Billing specialist A2A (Phase 2a) |
| returns-agent      | 9004          | —            | Returns specialist A2A (Phase 2a) |
| escalation-agent   | 9005          | —            | Escalation + ticket agent (2a)    |
| triage-agent       | 9001          | —            | Routing hub                       |
| frontend-api       | 9000          | 9000         | Public HTTP entry point           |

## Routing Test Inputs

Send each as `POST http://localhost:9000/inquiries` with body `{"text": "<message>"}`.

### 1. Tech-support path
```
{"text": "My laptop screen is flickering after the latest update"}
```
Expected route: triage → tech-support-agent → kb-mcp `search_knowledge_base`

### 2. Billing path
```
{"text": "Can you show me all invoices for my account?"}
```
Expected route: triage → billing-agent → billing-mcp `lookup_invoices`

### 3. Returns path — known order
```
{"text": "I want to return order ord-100"}
```
Expected route: triage → returns-agent → orders-mcp `lookup_order` (hits, `ord-100`) → LLM reply

### 4. Returns path — unknown order (escalation trigger)
```
{"text": "I need a refund for order ord-does-not-exist"}
```
Expected route: triage → returns-agent → orders-mcp `lookup_order` (empty result) → escalation-agent → ticket-mcp `create_ticket`

## Expected Deepest Span Hierarchy (Grafana/Tempo)

For the unknown-order escalation path the deepest expected chain is:

```
POST /inquiries
  └── A2A invoke_agent triage-agent
        └── chat <model>
              └── A2A invoke_agent returns-agent
                    └── execute_tool lookup_order
                    └── A2A invoke_agent escalation-agent
                          └── chat <model>
                                └── execute_tool create_ticket
```

All spans carry `OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318` and are
visible in Grafana → Explore → Tempo by service name or trace ID.

## Verified in This Environment

- **Unit / integration tests:** 27 tests pass (`uv run pytest -q`).
- **Compose config:** `docker compose -f infra/docker-compose.yaml config` parses without
  errors. All 6 new services are present with correct env wiring.
- **Ruff:** `uv run ruff check .` → `All checks passed!`

**Not verified here (same constraint as Phase 1):** Live LLM-driven multi-path traces
require `ANTHROPIC_API_KEY` to be set at `docker compose up` time and manual inspection
in the Grafana/Tempo UI. No automated assertion on actual trace shapes is made — the
unit tests use `FakeLLMClient` / `_FakeEscalation` and verify span names only.
