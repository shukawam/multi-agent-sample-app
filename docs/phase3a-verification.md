# Phase 3a Verification

## What Changed in Phase 3a

The OTel Collector's `traces` pipeline now fans out to **two backends simultaneously**:

- **Tempo** (via `otlp_http/lgtm`) — general-purpose distributed tracing, unchanged from earlier phases.
- **Langfuse** (via `otlp_http/langfuse`) — LLM-native observability: every `chat <model>` span becomes a Langfuse *generation* with model name, token usage, and provider surfaced from the OTel GenAI semantic convention attributes.

`metrics` and `logs` pipelines remain Tempo-only. Langfuse is opt-in: it runs under
`--profile langfuse` so the base stack (`docker compose up`) is unchanged.

---

## Running with Langfuse

```bash
docker compose --profile langfuse up --build -d
```

**First boot:** Langfuse runs DB migrations on startup. Wait **60–120 s** before the
`/api/public/health` endpoint returns 200. Subsequent boots are faster.

### UIs

| UI       | URL                       | Credentials                          |
|----------|---------------------------|--------------------------------------|
| Grafana  | http://localhost:3000     | (no login by default)                |
| Langfuse | http://localhost:3001     | `dev@example.com` / `localdev123`    |

> Langfuse's internal port is `3000`; it is published to host port `3001` to avoid
> colliding with Grafana.

---

## Service / Port Map (full stack with `--profile langfuse`)

| Service              | Internal port | Exposed port | Role                                       |
|----------------------|---------------|--------------|--------------------------------------------|
| lgtm                 | 3000 / 3200   | 3000 / 3200  | Grafana UI / Tempo HTTP API                |
| otel-collector       | 4318          | 4318         | OTLP HTTP ingest → Tempo + Langfuse        |
| langfuse-web         | 3000          | 3001         | Langfuse UI + OTLP ingest endpoint         |
| langfuse-worker      | —             | —            | Langfuse async processing worker           |
| langfuse-postgres    | 5432          | —            | Langfuse relational metadata store         |
| langfuse-clickhouse  | 8123 / 9000   | —            | Langfuse analytics store                   |
| langfuse-redis       | 6379          | —            | Langfuse queue / cache                     |
| langfuse-minio       | 9000          | 9090 (S3 API)| Langfuse blob store                        |

Base-stack services (kong, agents, MCP servers, frontend-api) are not repeated here; see
`docs/phase2b-verification.md`.

---

## Pinned Image Tags

| Service              | Image                                              | Tag                            |
|----------------------|----------------------------------------------------|--------------------------------|
| langfuse-web         | `docker.io/langfuse/langfuse`                      | `3.154.1`                      |
| langfuse-worker      | `docker.io/langfuse/langfuse-worker`               | `3.154.1`                      |
| langfuse-postgres    | `docker.io/postgres`                               | `17.5`                         |
| langfuse-clickhouse  | `docker.io/clickhouse/clickhouse-server`           | `24.12`                        |
| langfuse-redis       | `docker.io/redis`                                  | `7.4`                          |
| langfuse-minio       | `docker.io/minio/minio`                            | `RELEASE.2025-05-24T17-08-30Z` |

---

## The Fan-Out: 汎用観測 vs LLM特化観測

This is the core point of Phase 3a. The **same OTel GenAI trace data** lands in two places:

```
agent → otel-collector:4318
              │
              ├─── otlp_http/lgtm   → Tempo (Grafana)
              │                         汎用観測: full span tree, latency, errors
              │
              └─── otlp_http/langfuse → Langfuse
                                         LLM特化観測: generations, model, tokens
```

### What Tempo shows

All spans in the distributed trace: `POST /inquiries → A2A invoke_agent → chat <model> →
execute_tool → …`. Useful for latency breakdown, error attribution, and cross-service
call graphs. Langfuse is invisible here.

### What Langfuse shows

Every `chat <model>` span is promoted to a **Langfuse generation** because the span
carries OTel GenAI semantic convention attributes:

| OTel GenAI attribute          | Langfuse field       |
|-------------------------------|----------------------|
| `gen_ai.request.model`        | Model name           |
| `gen_ai.usage.input_tokens`   | Prompt tokens        |
| `gen_ai.usage.output_tokens`  | Completion tokens    |
| `gen_ai.provider.name`        | Provider             |

In Langfuse you can filter by model, compare token usage across agents, and see cost
estimates — none of which Tempo surfaces natively. Both backends consume the identical
OTLP payload; no extra instrumentation is needed.

---

## Key Seeding (Dev-Only, Non-Secret)

Langfuse credentials are seeded at first boot via `LANGFUSE_INIT_*` env vars on the
`langfuse-web` container:

| Variable                              | Value                        |
|---------------------------------------|------------------------------|
| `LANGFUSE_INIT_ORG_ID`                | `llm-o11y`                   |
| `LANGFUSE_INIT_ORG_NAME`              | `LLM O11y`                   |
| `LANGFUSE_INIT_PROJECT_ID`            | `support-app`                |
| `LANGFUSE_INIT_PROJECT_NAME`          | `Support App`                |
| `LANGFUSE_INIT_PROJECT_PUBLIC_KEY`    | `pk-lf-dev-0000000000000000` |
| `LANGFUSE_INIT_PROJECT_SECRET_KEY`    | `sk-lf-dev-0000000000000000` |
| `LANGFUSE_INIT_USER_EMAIL`            | `dev@example.com`            |
| `LANGFUSE_INIT_USER_PASSWORD`         | `localdev123`                |

These are development-only placeholder values committed to the repo intentionally.

The OTel Collector authenticates to Langfuse with HTTP Basic auth:

```
Authorization: Basic base64("pk-lf-dev-0000000000000000:sk-lf-dev-0000000000000000")
# = Basic cGstbGYtZGV2LTAwMDAwMDAwMDAwMDAwMDA6c2stbGYtZGV2LTAwMDAwMDAwMDAwMDAwMDA=
```

This is set in `config/otel-collector/config.yaml` under `exporters.otlp_http/langfuse.headers`.

---

## Running Without the Langfuse Profile

```bash
docker compose up --build -d   # base stack only — no Langfuse
```

The collector's `otlp_http/langfuse` exporter will fail to connect (Langfuse is not
running). It logs bounded export errors and retries for up to `max_elapsed_time: 30s`
before giving up on each batch. **Tempo tracing is unaffected** — the `otlp_http/lgtm`
exporter operates independently.

These errors are harmless if you are only using the base stack. Use `--profile langfuse`
for the full fan-out experience.

---

## Full Live Run (Requires Provider Keys + `--profile langfuse`)

1. Add provider keys to `.env`:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   OPENAI_API_KEY=sk-...
   ```

2. Start the full stack:
   ```bash
   docker compose --profile langfuse up --build -d
   ```

3. Wait for Langfuse to become healthy (first boot: ~60–120 s):
   ```bash
   curl -s http://localhost:3001/api/public/health
   # expect: {"status":"ok"}
   ```

4. Send a test inquiry:
   ```bash
   bash scripts/send_inquiry.sh
   # or
   curl -s -X POST http://localhost:9000/inquiries \
     -H "Content-Type: application/json" \
     -d '{"text": "My laptop screen is flickering after the latest update"}'
   ```

5. In **Grafana/Tempo** (http://localhost:3000):
   - Open Explore → Tempo, search by service name `frontend-api` or `triage-agent`.
   - Expand the `chat gpt-4o-mini` or `chat claude-sonnet-4-6` span.
   - Confirm `gen_ai.request.model`, `gen_ai.usage.input_tokens`,
     `gen_ai.usage.output_tokens`, `gen_ai.provider.name` attributes are present.

6. In **Langfuse** (http://localhost:3001, login `dev@example.com` / `localdev123`):
   - Open project "Support App" → Traces.
   - Find the trace by its ID (same as the Tempo trace ID).
   - Confirm `chat <model>` spans appear as **generations** with model and token usage.
   - Compare token counts across triage (OpenAI) and specialist (Anthropic) calls.

---

## Verified in This Environment

| Check                              | Result                                                                    |
|------------------------------------|---------------------------------------------------------------------------|
| `uv run pytest -q`                 | **29 passed** (1.19 s)                                                    |
| `uv run ruff check .`              | **All checks passed!**                                                    |
| `docker compose config`            | **OK** (warnings: API keys not set — expected without `.env`)             |
| Langfuse stack health              | `/api/public/health` → `{"status":"ok"}` with pinned tags                 |
| Probe trace fan-out                | Probe span sent via collector appeared in BOTH Langfuse (`/api/public/traces`) and Tempo (`/api/search`) with the same trace ID |

**Not verified here (no LLM provider keys):**

- Real agent-driven LLM generations with live token usage appearing in Langfuse.
- Non-zero `gen_ai.usage.input_tokens` / `gen_ai.usage.output_tokens` on real traces.
- Cost estimates in the Langfuse UI.

Unit tests use `FakeLLMClient`; no live LLM call is exercised.
