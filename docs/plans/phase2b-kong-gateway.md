# Phase 2b: Kong AI Gateway Integration — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Route every agent's LLM call through a **Kong AI Gateway** instead of calling Anthropic directly, with per-role provider routing (OpenAI for triage/escalation, Anthropic for specialists), so the gateway hop appears as a span in each trace and per-provider cost/latency/quality becomes observable.

**Architecture:** Kong runs DB-less (OSS `kong` image) with two **`ai-proxy`** routes — `/v1/anthropic` and `/v1/openai` — each normalizing OpenAI chat format to its provider. A new `GatewayLLMClient` (OpenAI-compatible, talks to a Kong route) replaces `AnthropicLLMClient` in the agents; provider keys move out of the agents into the Kong container. Kong's `opentelemetry` plugin exports spans to the existing OTel Collector (continuing the agent's W3C trace), and its `prometheus` plugin (`ai_metrics`) exposes `ai_llm_*` token/cost metrics. OSS `ai-proxy` (one provider per route) is the primary; Enterprise `ai-proxy-advanced` (balancing/failover) is documented as an optional upgrade, not implemented here.

**Tech Stack:** Adds the `openai` Python SDK (OpenAI-compatible client → Kong) and the `kong` OSS Docker image. Otherwise unchanged (uv, a2a-sdk, mcp, OpenTelemetry, Docker Compose with the `compose.yaml` anchors).

## Global Constraints

- Python **3.12+**, `uv`. New runtime dep: `openai` (pin a floor, e.g. `openai>=1.40`). Re-pin `uv.lock`.
- OTel attribute keys only via `services/_shared/obs/attributes.py` constants. The `GatewayLLMClient` reuses the existing `_set_genai_attrs` helper and emits the same `chat {model}` span shape as `AnthropicLLMClient` — `gen_ai.provider.name` is the **underlying provider** (`anthropic`/`openai`), not "kong".
- Agents no longer hold provider API keys; keys live in the **kong** container env only. Agents call Kong with a dummy key (Kong injects the real one).
- Docker: all new containers use the `compose.yaml` anchors (`<<: [*common, *build]` or `<<: *common`, `<<: *otel-env`), set `container_name`, and join `llm-o11y-network`. Pin the Kong image tag.
- **Do NOT host-publish Kong's proxy port** — a separate Kong already runs on this host's `:8000`. Agents reach it at `http://kong:8000` over the compose network.
- Kong config is DB-less declarative (`config/kong/kong.yml` via `KONG_DECLARATIVE_CONFIG`). Provider keys referenced via the env vault (`{vault://env/...}`).
- TDD; tests use `FakeLLMClient` / fakes + the shared `span_exporter` fixture (no new TracerProvider, no private OTel attrs). `uv run pytest` and `uv run ruff check .` must both be green.
- **Kong config/plugin schema is version-sensitive (drift risk, like a2a-sdk was).** The concrete `kong.yml` below is a starting point; validate it loads in the pinned Kong image and adjust nesting/field names to match that version, keeping the route paths (`/v1/anthropic`, `/v1/openai`) and the plugin set (ai-proxy ×2, opentelemetry, prometheus) intact.
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`; instrumentation rules: the `otel-genai-instrumentation` skill; component-addition pattern: the `new-agent` skill.

## Per-role provider routing (the observability story)

| Agent | Kong route | Provider | Model (pinned in Kong) |
|---|---|---|---|
| triage-agent | `/v1/openai` | openai | `gpt-4o-mini` |
| escalation-agent | `/v1/openai` | openai | `gpt-4o-mini` |
| tech-support-agent | `/v1/anthropic` | anthropic | `claude-sonnet-4-6` |
| billing-agent | `/v1/anthropic` | anthropic | `claude-sonnet-4-6` |
| returns-agent | `/v1/anthropic` | anthropic | `claude-sonnet-4-6` |

(Model ids are placeholders — confirm current valid ids at implementation time.)

## File Structure

```
services/_shared/llm.py            # MODIFY: add GatewayLLMClient + gateway_llm_from_env()
services/_shared/llm_test.py       # MODIFY: add gateway tests
pyproject.toml                     # MODIFY: add openai dep
config/kong/kong.yml               # NEW: DB-less declarative config (ai-proxy ×2 + otel + prometheus)
compose.yaml                       # MODIFY: + kong service; rewire 5 agents' env; .env wiring
.env.example                       # MODIFY: + OPENAI_API_KEY
services/{tech_support,billing,returns,escalation,triage}_agent/app.py  # MODIFY: use gateway_llm_from_env()
docs/phase2b-verification.md       # NEW
```

---

### Task 1: GatewayLLMClient + env factory (+ openai dep)

**Files:**
- Modify: `pyproject.toml` (add `openai>=1.40`), then `uv sync`
- Modify: `services/_shared/llm.py`
- Modify: `services/_shared/llm_test.py`

**Interfaces:**
- Consumes: `LLMResponse`, `_set_genai_attrs`, `_tracer` (existing in `llm.py`); `services._shared.obs.attributes`.
- Produces:
  - `class GatewayLLMClient` implementing the `LLMClient` protocol: `__init__(self, base_url: str, provider: str, api_key: str = "unused", client=None)` (uses `openai.AsyncOpenAI(base_url=, api_key=)` unless `client` injected); `async def chat(self, *, model, system, prompt) -> LLMResponse` emits a `chat {model}` span with `gen_ai.provider.name = provider`.
  - `def gateway_llm_from_env() -> GatewayLLMClient` — reads `LLM_GATEWAY_URL` (required) and `LLM_PROVIDER` (required).

- [ ] **Step 1: Add the dep**

Edit `pyproject.toml` `dependencies` to add `"openai>=1.40"`, then:
Run: `uv sync`
Expected: `openai` resolves and is added to `uv.lock`.

- [ ] **Step 2: Write the failing tests**

Append to `services/_shared/llm_test.py`:
```python
import types

from services._shared.llm import GatewayLLMClient, gateway_llm_from_env


class _FakeCompletions:
    async def create(self, *, model, messages):
        return types.SimpleNamespace(
            model="gpt-4o-mini",
            choices=[types.SimpleNamespace(
                message=types.SimpleNamespace(content="hi from gateway"),
                finish_reason="stop")],
            usage=types.SimpleNamespace(prompt_tokens=11, completion_tokens=4))


class _FakeOpenAI:
    def __init__(self):
        self.chat = types.SimpleNamespace(completions=_FakeCompletions())


async def test_gateway_llm_returns_response_and_emits_genai_span(span_exporter):
    client = GatewayLLMClient(base_url="http://kong:8000/v1/openai",
                              provider="openai", client=_FakeOpenAI())
    resp = await client.chat(model="gpt-4o-mini", system="s", prompt="p")
    assert resp.text == "hi from gateway"
    assert resp.input_tokens == 11
    assert resp.output_tokens == 4
    span = span_exporter.get_finished_spans()[0]
    assert span.name == "chat gpt-4o-mini"
    assert span.attributes[A.GEN_AI_PROVIDER_NAME] == "openai"
    assert span.attributes[A.GEN_AI_OPERATION_NAME] == "chat"


def test_gateway_llm_from_env_reads_url_and_provider(monkeypatch):
    monkeypatch.setenv("LLM_GATEWAY_URL", "http://kong:8000/v1/anthropic")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    client = gateway_llm_from_env()
    assert isinstance(client, GatewayLLMClient)
    assert client._provider == "anthropic"
```
(`A` is already imported in `llm_test.py` as `from services._shared.obs import attributes as A` — if a prior cleanup removed it, re-add it.)

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest services/_shared/llm_test.py -v`
Expected: FAIL (`ImportError: cannot import name 'GatewayLLMClient'`).

- [ ] **Step 4: Implement in `services/_shared/llm.py`**

Append:
```python
import os


class GatewayLLMClient:
    """LLMClient that talks to an OpenAI-compatible endpoint (Kong AI Gateway route).

    The gateway injects the real provider key, so `api_key` is a placeholder.
    `provider` is the underlying provider name used for the gen_ai.provider.name span attribute.
    """

    def __init__(self, base_url: str, provider: str, api_key: str = "unused", client=None):
        self._provider = provider
        if client is not None:
            self._client = client
        else:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(base_url=base_url, api_key=api_key)

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        with _tracer.start_as_current_span(f"chat {model}") as span:
            completion = await self._client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
            )
            choice = completion.choices[0]
            resp = LLMResponse(
                text=choice.message.content or "",
                model=completion.model,
                input_tokens=completion.usage.prompt_tokens,
                output_tokens=completion.usage.completion_tokens,
                finish_reason=choice.finish_reason or "stop",
            )
            _set_genai_attrs(span, provider=self._provider, model=model,
                             system=system, prompt=prompt, resp=resp)
            return resp


def gateway_llm_from_env() -> GatewayLLMClient:
    """Build a GatewayLLMClient from LLM_GATEWAY_URL + LLM_PROVIDER (both required)."""
    return GatewayLLMClient(
        base_url=os.environ["LLM_GATEWAY_URL"],
        provider=os.environ["LLM_PROVIDER"],
    )
```
(Place the `import os` with the other top-of-file imports rather than inline if ruff prefers — keep imports sorted; `uv run ruff check --fix .`.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/_shared/llm_test.py -v`
Expected: all pass. If the installed `openai` response shape differs, adjust extraction (`completion.choices[0].message.content`, `completion.usage.prompt_tokens`/`completion_tokens`) and note it; keep the `LLMResponse`/`chat` interface identical.

- [ ] **Step 6: Lint + commit**

Run: `uv run ruff check .` (fix if needed)
```bash
git add services/_shared/llm.py services/_shared/llm_test.py pyproject.toml uv.lock
git commit -m "feat(llm): GatewayLLMClient (OpenAI-compatible → Kong) + gateway_llm_from_env"
```

---

### Task 2: Kong declarative config + compose service

**Files:**
- Create: `config/kong/kong.yml`
- Modify: `compose.yaml` (add `kong` service)
- Modify: `.env.example` (add `OPENAI_API_KEY`)

**Interfaces:**
- Produces: a `kong` container on `llm-o11y-network` reachable at `http://kong:8000`, serving `/v1/anthropic` and `/v1/openai` via `ai-proxy`, exporting traces to `otel-collector:4318`, exposing `ai_llm_*` Prometheus metrics. Provider keys come from the kong container env (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) via the env vault.

- [ ] **Step 1: Write `config/kong/kong.yml`**

```yaml
_format_version: "3.0"

services:
  - name: anthropic-llm
    url: http://localhost:32000      # placeholder; ai-proxy overrides the upstream
    routes:
      - name: anthropic-chat
        paths:
          - /v1/anthropic
    plugins:
      - name: ai-proxy
        config:
          route_type: llm/v1/chat
          auth:
            header_name: x-api-key
            header_value: "{vault://env/ANTHROPIC_API_KEY}"
          model:
            provider: anthropic
            name: claude-sonnet-4-6
            options:
              anthropic_version: "2023-06-01"
          logging:
            log_statistics: true
            log_payloads: false

  - name: openai-llm
    url: http://localhost:32000
    routes:
      - name: openai-chat
        paths:
          - /v1/openai
    plugins:
      - name: ai-proxy
        config:
          route_type: llm/v1/chat
          auth:
            header_name: Authorization
            header_value: "Bearer {vault://env/OPENAI_API_KEY}"
          model:
            provider: openai
            name: gpt-4o-mini
          logging:
            log_statistics: true
            log_payloads: false

plugins:
  - name: opentelemetry
    config:
      traces_endpoint: http://otel-collector:4318/v1/traces
      resource_attributes:
        service.name: kong-ai-gateway
  - name: prometheus
    config:
      ai_metrics: true
```

- [ ] **Step 2: Add the `kong` service to `compose.yaml`**

```yaml
  kong:
    container_name: kong
    <<: *common
    image: kong:3.9               # OSS image; verify a current tag via `docker pull`
    environment:
      KONG_DATABASE: "off"
      KONG_DECLARATIVE_CONFIG: "/kong/kong.yml"
      KONG_PROXY_LISTEN: "0.0.0.0:8000"
      KONG_ADMIN_LISTEN: "0.0.0.0:8001"
      # Enable Kong's own tracing so the gateway hop joins the agent's W3C trace:
      KONG_TRACING_INSTRUMENTATIONS: "all"
      KONG_TRACING_SAMPLING_RATE: "1.0"
      # Provider keys for the ai-proxy env-vault references (empty is OK for config validation):
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
      OPENAI_API_KEY: "${OPENAI_API_KEY}"
    volumes:
      - "./config/kong/kong.yml:/kong/kong.yml:ro"
    depends_on:
      - otel-collector
    # Proxy port intentionally NOT published (a separate Kong owns this host's :8000).
    # Agents reach it at http://kong:8000 over llm-o11y-network.
```
Add `OPENAI_API_KEY=` to `.env.example`.

- [ ] **Step 3: Validate the config parses**

Run: `docker compose config`
Expected: parses; `kong` present, on `llm-o11y-network`, with the volume + env above.

- [ ] **Step 4: Verify Kong loads the declarative config (no API keys needed)**

Run:
```bash
docker compose up -d kong otel-collector lgtm
sleep 15
docker compose exec kong curl -s http://localhost:8001/routes | grep -o '"/v1/[a-z]*"' | sort -u
docker compose exec kong curl -s http://localhost:8001/plugins | grep -o '"name":"[a-z-]*"' | sort -u
docker compose logs kong | grep -iE "error|declarative" | tail -20
```
Expected: routes `/v1/anthropic` and `/v1/openai` present; plugins include `ai-proxy`, `opentelemetry`, `prometheus`; no config-load errors. The env-vault key references resolve lazily, so empty keys do not block startup. If a plugin field/nesting is rejected by this Kong version, adjust `kong.yml` to match its schema (keep routes + plugin set) and re-check.

- [ ] **Step 5: Tear down + commit**

```bash
docker compose down -v
git add config/kong/kong.yml compose.yaml .env.example
git commit -m "feat(kong): DB-less ai-proxy gateway (anthropic/openai routes) + otel/prometheus plugins"
```

---

### Task 3: Rewire the 5 LLM agents to the gateway

**Files:**
- Modify: `services/tech_support_agent/app.py`, `services/billing_agent/app.py`, `services/returns_agent/app.py`, `services/escalation_agent/app.py`, `services/triage_agent/app.py`
- Modify: `compose.yaml` (the 5 agents' `environment` + `depends_on`)

**Interfaces:**
- Consumes: `gateway_llm_from_env()` (Task 1); the `kong` service (Task 2).
- Produces: every agent builds its LLM client via `gateway_llm_from_env()` instead of `AnthropicLLMClient()`. No agent holds a provider key. `build_handler`/graph code is unchanged (the `LLMClient` protocol is satisfied identically). `frontend-api` is untouched (no LLM).

- [ ] **Step 1: Edit each agent `app.py`**

In all 5 files, replace the import `from services._shared.llm import AnthropicLLMClient` with `from services._shared.llm import gateway_llm_from_env`, and replace the `llm=AnthropicLLMClient()` argument with `llm=gateway_llm_from_env()`. Leave the `model=os.getenv("LLM_MODEL"|"TRIAGE_LLM_MODEL", <default>)` line as-is (the model is also pinned per Kong route; the client-sent model populates the request/span). Example — `services/billing_agent/app.py` becomes:
```python
import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import gateway_llm_from_env
from services._shared.mcp_client import McpToolClient
from services.billing_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["BILLING_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=gateway_llm_from_env(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"))
    return build_agent_app(
        name="billing-agent", description="Answers billing and invoice questions.",
        url=os.getenv("BILLING_URL", "http://localhost:9003"), handler=handler)
```
Apply the identical two-line change to `tech_support_agent/app.py`, `returns_agent/app.py`, `escalation_agent/app.py`, and `triage_agent/app.py` (returns_agent keeps its `escalation=AgentClient(...)` arg; triage keeps its `downstreams=...` arg and its `TRIAGE_LLM_MODEL` env).

- [ ] **Step 2: Run the suite to confirm no regressions**

Run: `uv run pytest -q`
Expected: all pass. The agent tests exercise `build_handler` with `FakeLLMClient` (not `create_app()`), so they are unaffected; this step confirms the imports/edits didn't break collection.

- [ ] **Step 3: Rewire the agents' compose env**

For each of the 5 agent services in `compose.yaml`: remove `ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"`, add `LLM_GATEWAY_URL` + `LLM_PROVIDER` per the routing table, and add `kong` to `depends_on`. Anthropic specialists use `http://kong:8000/v1/anthropic` + `LLM_PROVIDER: anthropic`; triage and escalation use `http://kong:8000/v1/openai` + `LLM_PROVIDER: openai`. Example (returns-agent `environment`):
```yaml
    environment:
      <<: *otel-env
      ORDERS_MCP_URL: "http://orders-mcp:8002/mcp"
      ESCALATION_URL: "http://escalation-agent:9005"
      RETURNS_URL: "http://returns-agent:9004"
      LLM_GATEWAY_URL: "http://kong:8000/v1/anthropic"
      LLM_PROVIDER: "anthropic"
```
and add `- kong` under that service's `depends_on`. Triage/escalation use the `/v1/openai` URL + `LLM_PROVIDER: openai`. Set triage's model via `TRIAGE_LLM_MODEL: gpt-4o-mini` and escalation's `LLM_MODEL: gpt-4o-mini` (so the client-sent model matches the OpenAI route).

- [ ] **Step 4: Validate compose**

Run: `docker compose config`
Expected: parses; the 5 agents have `LLM_GATEWAY_URL`/`LLM_PROVIDER`, no `ANTHROPIC_API_KEY`, and `kong` in `depends_on`. `kong` retains both provider keys.

- [ ] **Step 5: Commit**

```bash
git add services/*/app.py compose.yaml
git commit -m "feat(agents): route all LLM calls through Kong AI Gateway (per-role provider)"
```

---

### Task 4: Verification doc + final validation

**Files:**
- Create: `docs/phase2b-verification.md`

**Interfaces:**
- Consumes: the whole stack.
- Produces: documentation of the new gateway hop in traces, the per-role provider map, where `ai_llm_*` metrics live, the live steps (needing both provider keys), and an honest "verified in this environment" section.

- [ ] **Step 1: Write `docs/phase2b-verification.md`**

Cover:
- **Per-role provider routing** table (triage/escalation → OpenAI; specialists → Anthropic).
- **New in the trace:** the LLM `chat` span now has a child gateway span from `kong-ai-gateway` (Kong's `opentelemetry` plugin continues the W3C trace from the agent → Kong → provider). The expected fragment: `invoke_agent <agent> → chat <model> → (kong-ai-gateway span)`.
- **Metrics:** Kong exposes `ai_llm_tokens_total` / `ai_llm_cost_total` / `ai_llm_requests_total` (labels `ai_provider`, `ai_model`) via the `prometheus` plugin on Kong's status/admin endpoint. (Scraping into the LGTM Prometheus and dashboards is Phase 3.)
- **Full live run (needs BOTH `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` in `.env`):** `docker compose up --build -d`, `bash scripts/send_inquiry.sh`, then in Grafana/Tempo confirm the gateway span appears under the LLM `chat` span and that triage/escalation traffic shows `gen_ai.provider.name=openai` while specialists show `anthropic`.
- **Verified in this environment:** unit suite (`uv run pytest -q`), `uv run ruff check .`, `docker compose config`, and Kong loading the declarative config (routes + plugins present, no config errors — Task 2 Step 4). **Not verified (no keys):** live multi-provider completions + the gateway span in a real trace + `ai_llm_*` metric values.

- [ ] **Step 2: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass, ruff clean, compose valid.

- [ ] **Step 3: Commit**

```bash
git add docs/phase2b-verification.md
git commit -m "docs(phase2b): Kong gateway verification guide (per-role routing, gateway span, ai_llm metrics)"
```

---

## Self-Review

**Spec coverage (Phase 2b scope):**
- LLM access via Kong AI Gateway → Tasks 1 (client) + 2 (gateway) + 3 (rewire). ✓
- Multi-provider (Anthropic + OpenAI), per-role routing → routing table, Tasks 2–3. ✓
- Gateway-layer telemetry: OTel traces (gateway span joins the trace) + `ai_llm_*` metrics exposed → Task 2 (plugins), Task 4 (doc). Metric *scraping/dashboards* deferred to Phase 3 (logged, not silently dropped). ✓
- OSS `ai-proxy` primary; Enterprise `ai-proxy-advanced` documented as optional → noted in architecture + verification doc. ✓
- Out of scope: metric scraping into Prometheus + dashboards (Phase 3); Langfuse fan-out (Phase 3); seeded failures/evals (Phase 4).

**Placeholder scan:** No "TBD"/"similar to Task N". Task 3's repeated edit is fully specified (exact import + arg change) and every target file is enumerated with its provider/model — not a cross-reference.

**Type consistency:** `GatewayLLMClient.chat(*, model, system, prompt) -> LLMResponse` matches the `LLMClient` protocol and `FakeLLMClient`/`AnthropicLLMClient`; agents call `gateway_llm_from_env()` which returns a `GatewayLLMClient`. `LLMResponse` fields reused unchanged. Kong route paths (`/v1/anthropic`, `/v1/openai`) match the `LLM_GATEWAY_URL` values in compose.

## Notes for the executor

- **Highest risk = Kong config schema drift** (like a2a-sdk was). Do Task 2 carefully: pin the image, validate the declarative config actually loads (admin API shows the routes + plugins), and adjust field nesting to the installed version before moving on. Everything downstream assumes Kong is reachable at `http://kong:8000/v1/<provider>`.
- No API keys are available here, so live completions can't be exercised — validate config + Kong config-load + the unit suite, and document the live steps. Don't claim live multi-provider traces were verified.
- The agents' graph/test code does NOT change — only `app.py` wiring. If a test references `AnthropicLLMClient`, it shouldn't (tests use `FakeLLMClient`); leave `AnthropicLLMClient` in `llm.py` (still valid, just unused by agents now).
