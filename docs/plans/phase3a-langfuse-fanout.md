# Phase 3a: Langfuse Fan-out — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the OTel Collector fan out traces to BOTH Tempo (existing, via the LGTM stack) and a self-hosted **Langfuse**, so the exact same OTel GenAI traces also appear in an LLM-native backend — demonstrating the book's thesis "standard OTel GenAI conventions → standard backend." Langfuse runs behind a Compose **profile** so the base stack stays light.

**Architecture:** The single `otel-collector` remains the one fan-out point. Its `traces` pipeline gains a second exporter (`otlphttp/langfuse`) targeting Langfuse's OTLP ingest endpoint (`/api/public/otel`, **HTTP only** — Langfuse does not support OTLP gRPC) with HTTP Basic auth. The Langfuse self-host stack (web, worker, ClickHouse, Postgres, Redis/Valkey, MinIO) is added to `compose.yaml` under `profiles: ["langfuse"]`; project API keys are seeded deterministically via `LANGFUSE_INIT_*` env so the collector's Basic auth header is fixed. With the profile off, Langfuse containers don't start and the collector logs bounded export errors for the Langfuse exporter only (Tempo path is unaffected).

**Tech Stack:** No app/Python changes. Adds Langfuse self-host images + a collector exporter. Docker Compose profiles.

## Global Constraints

- The `otel-collector` stays the single fan-out point; do NOT route Langfuse from the apps directly. Apps/Kong keep exporting OTLP to `otel-collector:4318`.
- **Langfuse OTLP is HTTP only** — use the `otlphttp` exporter (NOT gRPC). Endpoint base `/api/public/otel` (the exporter appends `/v1/traces`).
- All new containers use the `compose.yaml` anchors where applicable (`<<: *common` for the network), set `container_name`, join `llm-o11y-network`, and pin image tags (no `:latest`).
- Heavy Langfuse services live under `profiles: ["langfuse"]`. The base `docker compose up` must remain unchanged (no Langfuse containers).
- Langfuse project keys are seeded via `LANGFUSE_INIT_ORG_ID` / `LANGFUSE_INIT_PROJECT_ID` / `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` / `LANGFUSE_INIT_PROJECT_SECRET_KEY` so the collector's `Authorization: Basic base64(pk:sk)` header is deterministic. Dev-only placeholder keys are fine (this is a local reference app); document that they are non-secret dev values.
- **Langfuse self-host compose is version-sensitive (drift risk, like Kong was).** Adapt from the official `langfuse/langfuse` `docker-compose.yml`, pin the versions you validate, and confirm live that the stack comes up and ingests a trace before committing.
- No LLM API keys are needed for this phase — a probe trace through the collector validates the Langfuse path (Langfuse ingests OTLP regardless of LLM calls).
- TDD does not apply (infra/config only); validate live. The Python unit suite (`uv run pytest -q`) and `uv run ruff check .` must remain green (they should be untouched). Reviews follow the `review-claude-implementation` skill (Japanese, findings-first).
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`. Phase 3b (metrics/dashboards) and 3c (Phoenix contrast) are separate plans.

## File Structure

```
compose.yaml                          # MODIFY: + Langfuse stack under profiles: ["langfuse"]
config/otel-collector/config.yaml     # MODIFY: + otlphttp/langfuse exporter in the traces pipeline
.env.example                          # MODIFY: + Langfuse dev init keys / secrets (documented non-secret)
docs/phase3a-verification.md          # NEW
```

---

### Task 1: Langfuse self-host stack behind a Compose profile

**Files:**
- Modify: `compose.yaml` (add the Langfuse services, all with `profiles: ["langfuse"]`)
- Modify: `.env.example` (add the Langfuse init keys + required secrets)

**Interfaces:**
- Produces: `docker compose --profile langfuse up -d` brings up a working Langfuse reachable at `http://localhost:3001` (host) / `http://langfuse-web:3000` (in-network), with a pre-seeded org/project and known public/secret keys. The base `docker compose up` (no profile) starts NONE of these.

**Why a fixed host port 3001:** Grafana already uses host `:3000`; map Langfuse web to host `3001:3000` to avoid collision. In-network it stays `langfuse-web:3000`.

- [ ] **Step 1: Obtain the official self-host compose as the source of truth**

Fetch the official `langfuse/langfuse` `docker-compose.yml` (the canonical self-host reference: https://github.com/langfuse/langfuse/blob/main/docker-compose.yml) and identify the required services: `langfuse-web`, `langfuse-worker`, `clickhouse`, `postgres`, `redis` (or `valkey`), `minio`, and their required env (NEXTAUTH_URL/SECRET, SALT, ENCRYPTION_KEY, DATABASE_URL, CLICKHOUSE_*, REDIS_*, S3/MinIO_*). Note the exact image tags it uses.

- [ ] **Step 2: Add the services to `compose.yaml` under the langfuse profile**

For every Langfuse service add `profiles: ["langfuse"]`, `container_name: <name>`, and `<<: *common` (so it joins `llm-o11y-network`). Pin each image to the tag from Step 1. Map `langfuse-web` host port `3001:3000`. Seed deterministic dev keys on `langfuse-web` (and `langfuse-worker` where the official compose sets shared secrets):
```yaml
      LANGFUSE_INIT_ORG_ID: "llm-o11y"
      LANGFUSE_INIT_PROJECT_ID: "support-app"
      LANGFUSE_INIT_PROJECT_PUBLIC_KEY: "pk-lf-dev-0000000000000000"
      LANGFUSE_INIT_PROJECT_SECRET_KEY: "sk-lf-dev-0000000000000000"
      LANGFUSE_INIT_USER_EMAIL: "dev@example.com"
      LANGFUSE_INIT_USER_NAME: "dev"
      LANGFUSE_INIT_USER_PASSWORD: "localdev123"
```
Keep all of ClickHouse/Postgres/Redis/MinIO internal (no host ports needed except langfuse-web 3001). Use the official compose's healthchecks for the datastores where provided; gate `langfuse-web`/`langfuse-worker` `depends_on` on them with `condition: service_healthy` where the official file does.

- [ ] **Step 3: Add the dev secrets to `.env.example`**

```
# Langfuse self-host (LOCAL DEV ONLY — non-secret placeholder values)
LANGFUSE_PUBLIC_KEY=pk-lf-dev-0000000000000000
LANGFUSE_SECRET_KEY=sk-lf-dev-0000000000000000
```
(The actual NEXTAUTH_SECRET/SALT/ENCRYPTION_KEY/datastore passwords can be hard-coded dev values directly in compose since this is a local reference app — note in `.env.example` that they are non-secret dev defaults.)

- [ ] **Step 4: Validate the base stack is unchanged**

Run: `docker compose config --services | sort` and confirm the Langfuse services appear, then:
Run: `docker compose config --profile langfuse --services | sort`
Expected: base service list does NOT include Langfuse services; with `--profile langfuse` they DO appear. (Compose only includes profile services when the profile is active.)

- [ ] **Step 5: Bring Langfuse up live and confirm it works**

Run:
```bash
docker compose --profile langfuse up -d
# wait for datastores + web to become healthy (Langfuse first-boot runs migrations; allow 60-90s)
docker compose --profile langfuse ps
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:3001/api/public/health
```
Expected: `langfuse-web` healthy/Up; health endpoint returns `200`. If first-boot migrations need more time, poll. Record the exact image tags that worked. If the official compose's env/service shape differs from this plan, adapt to it (keep the profile, network, container_name, seeded keys, and host port 3001).

- [ ] **Step 6: Tear down + commit**

```bash
docker compose --profile langfuse down -v
git add compose.yaml .env.example
git commit -m "feat(langfuse): self-host stack behind compose profile 'langfuse' (seeded dev keys)"
```

---

### Task 2: Collector fan-out to Langfuse

**Files:**
- Modify: `config/otel-collector/config.yaml`

**Interfaces:**
- Consumes: the running Langfuse from Task 1 (under the profile); the seeded pk/sk.
- Produces: the collector's `traces` pipeline exports to BOTH `otlp_http/lgtm` (Tempo) and `otlphttp/langfuse`. A trace sent to the collector appears in BOTH Tempo and Langfuse.

- [ ] **Step 1: Compute the Basic auth header**

Run: `printf 'pk-lf-dev-0000000000000000:sk-lf-dev-0000000000000000' | base64`
Use the output in the exporter header below (record it).

- [ ] **Step 2: Add the Langfuse exporter + wire the traces pipeline**

Edit `config/otel-collector/config.yaml`:
```yaml
exporters:
  otlp_http/lgtm:
    endpoint: http://lgtm:4318
  otlphttp/langfuse:
    endpoint: http://langfuse-web:3000/api/public/otel
    headers:
      Authorization: "Basic <BASE64_FROM_STEP_1>"
    retry_on_failure:
      enabled: true
      max_elapsed_time: 30s     # bounded so errors don't accumulate when the profile is off
    sending_queue:
      enabled: true
      queue_size: 1000
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlp_http/lgtm, otlphttp/langfuse]
    metrics:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlp_http/lgtm]
    logs:
      receivers: [otlp]
      processors: [batch]
      exporters: [otlp_http/lgtm]
```
(Only the `traces` pipeline fans out to Langfuse; metrics/logs stay on Tempo/LGTM.)

- [ ] **Step 3: Validate config parses**

Run: `docker compose config >/dev/null && echo OK`
Expected: OK (compose still valid; the collector config file isn't parsed by compose, but the volume mount is intact).

- [ ] **Step 4: Live end-to-end — a probe trace reaches Langfuse**

Run:
```bash
docker compose --profile langfuse up -d
sleep 75   # Langfuse first-boot
# emit a probe span through the collector (reuse the Phase 1 technique):
OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 uv run python -c "
from services._shared.obs.telemetry import init_telemetry, get_tracer
from opentelemetry.sdk.trace import TracerProvider
# minimal: init + one span + flush
init_telemetry('verify-langfuse')
t = get_tracer('probe')
with t.start_as_current_span('chat probe-model') as s:
    s.set_attribute('gen_ai.provider.name','anthropic')
    s.set_attribute('gen_ai.operation.name','chat')
from opentelemetry import trace
trace.get_tracer_provider().force_flush()
"
sleep 10
# confirm it landed in Langfuse via the public API (Basic auth with the seeded keys):
curl -s -u "pk-lf-dev-0000000000000000:sk-lf-dev-0000000000000000" \
  "http://localhost:3001/api/public/traces?limit=5" | head -c 800; echo
```
Expected: the Langfuse `/api/public/traces` response contains a recent trace from `verify-langfuse` (or the span/observation). Also confirm the same probe is in Tempo (`docker compose exec lgtm curl -s 'http://localhost:3200/api/search?tags=service.name%3Dverify-langfuse'`). If `init_telemetry` only configures traces (it does), the probe is sufficient. Adjust the probe if `force_flush` access differs.

- [ ] **Step 5: Tear down + commit**

```bash
docker compose --profile langfuse down -v
git add config/otel-collector/config.yaml
git commit -m "feat(collector): fan out traces to Langfuse (otlphttp) alongside Tempo"
```

---

### Task 3: Verification doc

**Files:**
- Create: `docs/phase3a-verification.md`

**Interfaces:**
- Produces: documentation of how to run with the Langfuse profile, what to compare in Langfuse vs Tempo, the seeded keys, and the without-profile caveat.

- [ ] **Step 1: Write `docs/phase3a-verification.md`**

Cover:
- **Run with Langfuse:** `docker compose --profile langfuse up --build -d`; Grafana at `http://localhost:3000`, Langfuse UI at `http://localhost:3001` (login `dev@example.com` / `localdev123`).
- **The fan-out:** one trace now lands in BOTH Tempo (general observability) and Langfuse (LLM-native). In Langfuse, the `chat <model>` spans show up as generations with model + token usage from the OTel GenAI attributes (`gen_ai.request.model`, `gen_ai.usage.input_tokens`/`output_tokens`, `gen_ai.provider.name`). This is the book's "汎用観測 vs LLM特化観測" contrast on the SAME OTel data.
- **Seeded keys:** the project public/secret keys are seeded via `LANGFUSE_INIT_*` (dev-only, non-secret); the collector authenticates with `Basic base64(pk:sk)`.
- **Without the profile:** `docker compose up` does NOT start Langfuse; the collector logs bounded `otlphttp/langfuse` export errors (Tempo unaffected). To avoid them, run with `--profile langfuse` (or ignore — they are harmless and bounded by `max_elapsed_time`).
- **Verified in this environment:** Langfuse stack comes up healthy (`/api/public/health` 200); a probe trace sent via the collector appears in BOTH Langfuse (`/api/public/traces`) and Tempo. **Not verified (no LLM keys):** real agent-driven generations with live token usage in Langfuse (documented run needs provider keys + `--profile langfuse`).

- [ ] **Step 2: Final validation + commit**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass (unchanged), ruff clean, compose valid.
```bash
git add docs/phase3a-verification.md
git commit -m "docs(phase3a): Langfuse fan-out verification (profile, key seeding, Tempo vs Langfuse)"
```

---

## Self-Review

**Spec coverage (Phase 3a slice):**
- Langfuse fan-out (collector → Tempo + Langfuse) on the same OTel GenAI traces → Tasks 1+2. ✓
- Heavy backend opt-in via Compose profile, base stack unchanged → Task 1 (profiles), validated in Task 1 Step 4. ✓
- "汎用観測 vs LLM特化観測" contrast documented → Task 3. ✓
- Deferred to later Phase 3 slices: metrics scrape + dashboards (3b), Phoenix/OpenInference contrast (3c). Stated, not silently dropped.

**Placeholder scan:** No "TBD". Task 1 intentionally adapts the official Langfuse compose (its exact service/env shape is version-specific) and validates live — this is a concrete "fetch + adapt + verify" instruction, not deferred work. The base64 header and image tags are produced/recorded during execution.

**Type consistency:** No code interfaces change. The collector exporter id `otlphttp/langfuse` is used consistently in the exporter map and the traces pipeline. The seeded keys (`pk-lf-dev-…`/`sk-lf-dev-…`) are identical across the compose init env, the Basic auth header, and the verification curls.

## Notes for the executor

- **Highest risk = Langfuse self-host compose drift** (like Kong). Do Task 1 empirically: start from the official compose, pin what actually boots, and confirm `/api/public/health` is 200 before committing. Everything in Task 2 assumes Langfuse is reachable at `langfuse-web:3000` with the seeded keys.
- Langfuse first boot runs DB migrations — be patient (60–90s) before health passes.
- Keep the collector's Langfuse exporter retry bounded so base-stack (no profile) runs don't accumulate errors.
- No app/Python edits — if `uv run pytest` count changes, something unintended happened; investigate.
