# Phase 1: Minimal End-to-End Skeleton — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove a single user request flows `frontend-api → triage-agent → tech-support-agent → kb-mcp` and appears as **one distributed trace** in Grafana/Tempo, with LLM spans carrying OTel GenAI attributes and MCP spans carrying MCP attributes.

**Architecture:** Each agent is an independent A2A server (JSON-RPC over HTTP); agents call tools via MCP (streamable-http); LLM access goes through a thin `LLMClient` abstraction (real Anthropic now, Kong AI Gateway in Phase 2). All SDK churn (a2a-sdk, mcp) is wrapped behind stable helpers in `services/_shared/` so service code never touches raw SDK APIs. OTel SDK exports OTLP/HTTP to an OTel Collector, which fans traces out to Tempo (via `grafana/otel-lgtm`).

**Tech Stack:** Python 3.12+, `a2a-sdk`, `mcp` (FastMCP), `langgraph`/`langchain`, `anthropic`, `opentelemetry-sdk` + OTLP/HTTP exporter, `httpx`, `pytest`/`pytest-asyncio`, `ruff`, `uv`, Docker Compose (`otel/opentelemetry-collector-contrib`, `grafana/otel-lgtm`).

## Global Constraints

- Python **3.12+**. Manage deps with **`uv`** (workspace at repo root).
- **Pin every dependency and Docker image tag.** At install time pin the resolved versions (target floors: `a2a-sdk>=1.1.0`, `mcp>=1.28.0,<2` — `mcp` v2 is imminent and breaking; `opentelemetry-sdk>=1.33`). Record exact pins in `pyproject.toml`.
- **OTel attribute keys are referenced only via constants** in `services/_shared/obs/attributes.py` — never inline string literals.
- Provider attribute is **`gen_ai.provider.name`** (NOT the renamed-away `gen_ai.system`).
- LLM message-content capture is **OFF by default**; gated by env `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`. Experimental semconv opt-in: `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`.
- OTLP export is **HTTP** (`http://localhost:4318` locally, `http://otel-collector:4318` in compose). No gRPC exporter.
- MCP transport is **streamable-http** (so W3C `traceparent` propagates via HTTP headers).
- TDD throughout. Commit after each green task.
- The canonical design is `docs/specs/llm-observability-multi-agent-design.md`; instrumentation details live in the `otel-genai-instrumentation` skill.

---

### Task 1: Repo scaffold + tooling

**Files:**
- Create: `pyproject.toml`, `.python-version`, `.gitignore`, `ruff.toml`, `conftest.py`
- Create: `services/_shared/__init__.py`, `services/__init__.py`

**Interfaces:**
- Produces: a `uv`-managed workspace where `uv run pytest` and `uv run ruff check` work; importable package root `services`.

- [ ] **Step 1: Create `pyproject.toml`**

```toml
[project]
name = "support-observability"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "a2a-sdk[http-server,telemetry]>=1.1.0",
    "mcp>=1.28.0,<2",
    "langgraph>=0.2",
    "langchain-core>=0.3",
    "anthropic>=0.40",
    "opentelemetry-sdk>=1.33",
    "opentelemetry-exporter-otlp-proto-http>=1.33",
    "opentelemetry-instrumentation-httpx>=0.54b0",
    "httpx>=0.27",
    "pydantic>=2",
]

[dependency-groups]
dev = ["pytest>=8", "pytest-asyncio>=0.24", "ruff>=0.6"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["services", "mcp-servers", "tests"]

[tool.setuptools.packages.find]
include = ["services*", "mcp_servers*"]
```

- [ ] **Step 2: Create `.python-version`, `ruff.toml`, `.gitignore`**

`.python-version`:
```
3.12
```
`ruff.toml`:
```toml
line-length = 100
target-version = "py312"
[lint]
select = ["E", "F", "I", "UP", "B"]
```
`.gitignore`:
```
.venv/
__pycache__/
*.pyc
.pytest_cache/
.env
.claude/settings.local.json
```

- [ ] **Step 3: Create empty package markers and root `conftest.py`**

`conftest.py`:
```python
# Ensures repo root is importable so `services...` packages resolve in tests.
```
Create empty `services/__init__.py` and `services/_shared/__init__.py`.

- [ ] **Step 4: Install and verify toolchain**

Run: `uv sync && uv run ruff check . && uv run pytest -q`
Expected: deps resolve; ruff passes; pytest reports "no tests ran" (exit 5 is acceptable here).

- [ ] **Step 5: Commit**

```bash
git init && git add -A
git commit -m "chore: scaffold uv workspace, ruff, pytest"
```

---

### Task 2: Shared OTel telemetry init + attribute constants

**Files:**
- Create: `services/_shared/obs/__init__.py`
- Create: `services/_shared/obs/attributes.py`
- Create: `services/_shared/obs/telemetry.py`
- Test: `services/_shared/obs/telemetry_test.py`

**Interfaces:**
- Produces:
  - `attributes.py` module-level str constants: `GEN_AI_PROVIDER_NAME="gen_ai.provider.name"`, `GEN_AI_OPERATION_NAME="gen_ai.operation.name"`, `GEN_AI_REQUEST_MODEL="gen_ai.request.model"`, `GEN_AI_RESPONSE_MODEL="gen_ai.response.model"`, `GEN_AI_RESPONSE_FINISH_REASONS="gen_ai.response.finish_reasons"`, `GEN_AI_USAGE_INPUT_TOKENS="gen_ai.usage.input_tokens"`, `GEN_AI_USAGE_OUTPUT_TOKENS="gen_ai.usage.output_tokens"`, `GEN_AI_AGENT_NAME="gen_ai.agent.name"`, `GEN_AI_TOOL_NAME="gen_ai.tool.name"`, `GEN_AI_INPUT_MESSAGES="gen_ai.input.messages"`, `GEN_AI_OUTPUT_MESSAGES="gen_ai.output.messages"`, `MCP_METHOD_NAME="mcp.method.name"`, `MCP_SESSION_ID="mcp.session.id"`.
  - `telemetry.init_telemetry(service_name: str) -> None` — idempotent; installs a global `TracerProvider` with an OTLP/HTTP span exporter (endpoint from `OTEL_EXPORTER_OTLP_ENDPOINT`, default `http://localhost:4318`) and `service.name` resource. Also instruments httpx.
  - `telemetry.get_tracer(name: str)` — returns an OTel `Tracer`.
  - `telemetry.capture_content_enabled() -> bool` — reads `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT`.

- [ ] **Step 1: Write the failing test**

`services/_shared/obs/telemetry_test.py`:
```python
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry import trace

from services._shared.obs import telemetry, attributes


def test_attribute_constants_use_current_genai_names():
    assert attributes.GEN_AI_PROVIDER_NAME == "gen_ai.provider.name"
    assert not hasattr(attributes, "GEN_AI_SYSTEM")  # renamed away; must not exist


def test_get_tracer_emits_span_to_provider():
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    tracer = telemetry.get_tracer("test")
    with tracer.start_as_current_span("unit"):
        pass

    spans = exporter.get_finished_spans()
    assert [s.name for s in spans] == ["unit"]


def test_capture_content_defaults_off(monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    assert telemetry.capture_content_enabled() is False
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/_shared/obs/telemetry_test.py -v`
Expected: FAIL (`ModuleNotFoundError: services._shared.obs`).

- [ ] **Step 3: Write `attributes.py`**

```python
GEN_AI_PROVIDER_NAME = "gen_ai.provider.name"
GEN_AI_OPERATION_NAME = "gen_ai.operation.name"
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
GEN_AI_AGENT_NAME = "gen_ai.agent.name"
GEN_AI_TOOL_NAME = "gen_ai.tool.name"
GEN_AI_INPUT_MESSAGES = "gen_ai.input.messages"
GEN_AI_OUTPUT_MESSAGES = "gen_ai.output.messages"
MCP_METHOD_NAME = "mcp.method.name"
MCP_SESSION_ID = "mcp.session.id"
```

- [ ] **Step 4: Write `telemetry.py`**

```python
import os
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

_initialized = False


def init_telemetry(service_name: str) -> None:
    global _initialized
    if _initialized:
        return
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
    )
    trace.set_tracer_provider(provider)
    HTTPXClientInstrumentor().instrument()  # propagates traceparent on outbound A2A/MCP calls
    _initialized = True


def get_tracer(name: str):
    return trace.get_tracer(name)


def capture_content_enabled() -> bool:
    return os.getenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "").lower() == "true"
```
Create empty `services/_shared/obs/__init__.py`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/_shared/obs/telemetry_test.py -v`
Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add services/_shared/obs pyproject.toml
git commit -m "feat(obs): shared OTel init and GenAI/MCP attribute constants"
```

---

### Task 3: Shared LLM client (Fake + Anthropic) with GenAI span

**Files:**
- Create: `services/_shared/llm.py`
- Test: `services/_shared/llm_test.py`

**Interfaces:**
- Produces:
  - `@dataclass LLMResponse(text: str, model: str, input_tokens: int, output_tokens: int, finish_reason: str)`
  - `class LLMClient(Protocol): async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse`
  - `class FakeLLMClient(LLMClient)`: `__init__(self, reply: str, input_tokens=10, output_tokens=5, finish_reason="stop")`; returns a fixed `LLMResponse`, and emits a GenAI `chat` span.
  - `class AnthropicLLMClient(LLMClient)`: wraps `anthropic.AsyncAnthropic`; emits the same span shape.
  - Both emit a span named `chat {model}` with `gen_ai.operation.name="chat"`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens/output_tokens`. Content attributes set only when `capture_content_enabled()`.

- [ ] **Step 1: Write the failing test**

`services/_shared/llm_test.py`:
```python
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A


@pytest.fixture
def exporter():
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    trace.set_tracer_provider(provider)
    return exp


async def test_fake_llm_returns_reply_and_emits_genai_span(exporter, monkeypatch):
    monkeypatch.delenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", raising=False)
    client = FakeLLMClient(reply="hello", input_tokens=12, output_tokens=3)

    resp = await client.chat(model="claude-x", system="be nice", prompt="hi")

    assert resp.text == "hello"
    assert resp.input_tokens == 12
    span = exporter.get_finished_spans()[0]
    assert span.name == "chat claude-x"
    assert span.attributes[A.GEN_AI_OPERATION_NAME] == "chat"
    assert span.attributes[A.GEN_AI_PROVIDER_NAME] == "fake"
    assert span.attributes[A.GEN_AI_USAGE_INPUT_TOKENS] == 12
    assert A.GEN_AI_INPUT_MESSAGES not in span.attributes  # content capture off by default


async def test_fake_llm_captures_content_when_enabled(exporter, monkeypatch):
    monkeypatch.setenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
    client = FakeLLMClient(reply="hi")
    await client.chat(model="m", system="s", prompt="p")
    span = exporter.get_finished_spans()[0]
    assert span.attributes[A.GEN_AI_INPUT_MESSAGES]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/_shared/llm_test.py -v`
Expected: FAIL (`ModuleNotFoundError: services._shared.llm`).

- [ ] **Step 3: Write `llm.py`**

```python
import json
from dataclasses import dataclass
from typing import Protocol

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer, capture_content_enabled

_tracer = get_tracer("llm")


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str


def _set_genai_attrs(span, *, provider, model, system, prompt, resp: "LLMResponse"):
    span.set_attribute(A.GEN_AI_OPERATION_NAME, "chat")
    span.set_attribute(A.GEN_AI_PROVIDER_NAME, provider)
    span.set_attribute(A.GEN_AI_REQUEST_MODEL, model)
    span.set_attribute(A.GEN_AI_RESPONSE_MODEL, resp.model)
    span.set_attribute(A.GEN_AI_RESPONSE_FINISH_REASONS, [resp.finish_reason])
    span.set_attribute(A.GEN_AI_USAGE_INPUT_TOKENS, resp.input_tokens)
    span.set_attribute(A.GEN_AI_USAGE_OUTPUT_TOKENS, resp.output_tokens)
    if capture_content_enabled():
        span.set_attribute(A.GEN_AI_INPUT_MESSAGES, json.dumps(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}]))
        span.set_attribute(A.GEN_AI_OUTPUT_MESSAGES, json.dumps(
            [{"role": "assistant", "content": resp.text}]))


class LLMClient(Protocol):
    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse: ...


class FakeLLMClient:
    def __init__(self, reply: str, input_tokens: int = 10, output_tokens: int = 5,
                 finish_reason: str = "stop"):
        self._reply, self._in, self._out, self._fin = reply, input_tokens, output_tokens, finish_reason

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        with _tracer.start_as_current_span(f"chat {model}") as span:
            resp = LLMResponse(self._reply, model, self._in, self._out, self._fin)
            _set_genai_attrs(span, provider="fake", model=model, system=system,
                             prompt=prompt, resp=resp)
            return resp


class AnthropicLLMClient:
    def __init__(self, client=None):
        import anthropic
        self._client = client or anthropic.AsyncAnthropic()

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        with _tracer.start_as_current_span(f"chat {model}") as span:
            msg = await self._client.messages.create(
                model=model, max_tokens=512, system=system,
                messages=[{"role": "user", "content": prompt}])
            resp = LLMResponse(
                text=msg.content[0].text, model=msg.model,
                input_tokens=msg.usage.input_tokens, output_tokens=msg.usage.output_tokens,
                finish_reason=msg.stop_reason or "stop")
            _set_genai_attrs(span, provider="anthropic", model=model, system=system,
                             prompt=prompt, resp=resp)
            return resp
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest services/_shared/llm_test.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add services/_shared/llm.py services/_shared/llm_test.py
git commit -m "feat(llm): LLMClient with Fake/Anthropic impls and GenAI span"
```

---

### Task 4: kb-mcp server (FastMCP, streamable-http) + tool logic

**Files:**
- Create: `mcp-servers/__init__.py`, `mcp_servers/__init__.py` shim? — use directory `mcp_servers/kb_mcp/` (import-safe name)
- Create: `mcp_servers/__init__.py`, `mcp_servers/kb_mcp/__init__.py`, `mcp_servers/kb_mcp/data.py`, `mcp_servers/kb_mcp/server.py`
- Test: `mcp_servers/kb_mcp/server_test.py`

**Interfaces:**
- Produces:
  - `data.KB_DOCS: list[dict]` — small fixed corpus, each `{"id": str, "title": str, "text": str, "keywords": list[str]}`.
  - `server.search_kb(query: str) -> list[dict]` — pure function returning matching docs (case-insensitive keyword/substring match), `[]` when no match. **This is the testable core.**
  - `server.mcp` — a `FastMCP` instance exposing `search_kb` as a tool, runnable via `transport="streamable-http"`.

- [ ] **Step 1: Write the failing test**

`mcp_servers/kb_mcp/server_test.py`:
```python
from mcp_servers.kb_mcp.server import search_kb


def test_search_kb_finds_by_keyword():
    results = search_kb("password reset")
    assert any("password" in d["title"].lower() or "password" in d["text"].lower()
               for d in results)


def test_search_kb_returns_empty_on_no_match():
    assert search_kb("zzz-nonexistent-topic") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest mcp_servers/kb_mcp/server_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `data.py` and `server.py`**

`mcp_servers/kb_mcp/data.py`:
```python
KB_DOCS = [
    {"id": "kb-1", "title": "How to reset your password",
     "text": "Go to settings, click reset password, check your email.",
     "keywords": ["password", "reset", "login"]},
    {"id": "kb-2", "title": "Configuring webhooks",
     "text": "Webhooks are configured under integrations. Provide an HTTPS URL.",
     "keywords": ["webhook", "integration", "api"]},
    {"id": "kb-3", "title": "Rate limits explained",
     "text": "The API allows 100 requests per minute by default.",
     "keywords": ["rate limit", "api", "429"]},
]
```
`mcp_servers/kb_mcp/server.py`:
```python
from mcp.server.fastmcp import FastMCP
from mcp_servers.kb_mcp.data import KB_DOCS

mcp = FastMCP("kb-mcp", json_response=True, stateless_http=True)


def search_kb(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for doc in KB_DOCS:
        haystack = " ".join([doc["title"], doc["text"], *doc["keywords"]]).lower()
        if any(term in haystack for term in q.split()):
            hits.append(doc)
    return hits


@mcp.tool()
def search_knowledge_base(query: str) -> list[dict]:
    """Search the support knowledge base for articles relevant to the query."""
    return search_kb(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
```
Create empty `mcp_servers/__init__.py` and `mcp_servers/kb_mcp/__init__.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest mcp_servers/kb_mcp/server_test.py -v`
Expected: 2 passed.

- [ ] **Step 5: Smoke-run the server, then stop it**

Run: `uv run python -m mcp_servers.kb_mcp.server &` then `sleep 2 && curl -s http://localhost:8000/mcp -H 'accept: application/json' ; kill %1`
Expected: server starts without import errors (HTTP response/headers returned). If the default port/path differs by `mcp` version, note the actual values in `mcp_servers/kb_mcp/README.md`.

- [ ] **Step 6: Commit**

```bash
git add mcp_servers pyproject.toml
git commit -m "feat(kb-mcp): FastMCP streamable-http server with search_knowledge_base tool"
```

---

### Task 5: Shared MCP tool client wrapper with MCP span

**Files:**
- Create: `services/_shared/mcp_client.py`
- Test: `services/_shared/mcp_client_test.py`

**Interfaces:**
- Consumes: a running streamable-http MCP server (kb-mcp) for the integration test.
- Produces:
  - `class McpToolClient: __init__(self, base_url: str)`; `async def call_tool(self, name: str, arguments: dict) -> list[dict] | dict | str` — opens a streamable-http session, calls the tool, returns the structured result. Emits a span named `execute_tool {name}` with `mcp.method.name="tools/call"`, `gen_ai.operation.name="execute_tool"`, `gen_ai.tool.name=name`. httpx instrumentation (from Task 2) injects `traceparent` so the MCP-server side links to the same trace.

- [ ] **Step 1: Write the failing test (integration against a live kb-mcp)**

`services/_shared/mcp_client_test.py`:
```python
import os
import socket
import subprocess
import time
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A


def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


@pytest.fixture
def kb_server():
    port = _free_port()
    env = {**os.environ, "FASTMCP_PORT": str(port)}
    proc = subprocess.Popen(["uv", "run", "python", "-m", "mcp_servers.kb_mcp.server"], env=env)
    time.sleep(3)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate(); proc.wait(timeout=10)


async def test_call_tool_returns_results_and_emits_mcp_span(kb_server):
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    trace.set_tracer_provider(provider)

    client = McpToolClient(kb_server)
    result = await client.call_tool("search_knowledge_base", {"query": "password"})

    assert result  # non-empty hits
    span = [s for s in exp.get_finished_spans() if s.name.startswith("execute_tool")][0]
    assert span.attributes[A.GEN_AI_TOOL_NAME] == "search_knowledge_base"
    assert span.attributes[A.MCP_METHOD_NAME] == "tools/call"
```

> Note: `FASTMCP_PORT` is the env var FastMCP reads for its HTTP port; if the installed `mcp` version uses a different var/flag, adjust the fixture and record it in `mcp_servers/kb_mcp/README.md`.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/_shared/mcp_client_test.py -v`
Expected: FAIL (`ModuleNotFoundError: services._shared.mcp_client`).

- [ ] **Step 3: Write `mcp_client.py`**

```python
import json
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("mcp-client")


class McpToolClient:
    def __init__(self, base_url: str):
        self._base_url = base_url

    async def call_tool(self, name: str, arguments: dict):
        with _tracer.start_as_current_span(f"execute_tool {name}") as span:
            span.set_attribute(A.GEN_AI_OPERATION_NAME, "execute_tool")
            span.set_attribute(A.GEN_AI_TOOL_NAME, name)
            span.set_attribute(A.MCP_METHOD_NAME, "tools/call")
            async with streamablehttp_client(self._base_url) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
            # FastMCP returns structured content; prefer structuredContent, else text.
            if getattr(result, "structuredContent", None) is not None:
                return result.structuredContent
            texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
            return json.loads(texts[0]) if texts else None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest services/_shared/mcp_client_test.py -v`
Expected: 1 passed. If import paths under `mcp.client.streamable_http` differ in the installed version, fix to match and re-run.

- [ ] **Step 5: Commit**

```bash
git add services/_shared/mcp_client.py services/_shared/mcp_client_test.py
git commit -m "feat(shared): MCP tool client wrapper with execute_tool span"
```

---

### Task 6: Shared A2A server/client wrappers

**Files:**
- Create: `services/_shared/a2a_app.py`
- Create: `services/_shared/a2a_client.py`
- Test: `services/_shared/a2a_test.py`

**Interfaces:**
- Produces:
  - `a2a_app.build_agent_app(*, name: str, description: str, url: str, handler) -> ASGIApp` — `handler` is `async def (text: str) -> str`. Wraps the user handler in an `a2a-sdk` `AgentExecutor` + `DefaultRequestHandler` + `A2AStarletteApplication`, exposing the agent's Agent Card at `/.well-known/agent.json` and accepting A2A messages.
  - `a2a_client.AgentClient: __init__(self, base_url: str)`; `async def ask(self, text: str) -> str` — resolves the remote Agent Card and sends a message, returning the agent's text reply.
- Consumes: nothing from prior tasks except telemetry (httpx auto-instrumented → trace context propagates across the A2A HTTP boundary; the `a2a-sdk[telemetry]` extra adds `a2a.*` spans).

- [ ] **Step 1: Write the failing test (in-process server via httpx ASGI transport)**

`services/_shared/a2a_test.py`:
```python
import httpx
import pytest
from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient


@pytest.fixture
def echo_app():
    async def handler(text: str) -> str:
        return f"echo: {text}"
    return build_agent_app(
        name="echo-agent", description="echoes input",
        url="http://test", handler=handler)


async def test_agent_card_served(echo_app):
    transport = httpx.ASGITransport(app=echo_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        resp = await http.get("/.well-known/agent.json")
        assert resp.status_code == 200
        assert resp.json()["name"] == "echo-agent"


async def test_client_ask_round_trips(echo_app):
    transport = httpx.ASGITransport(app=echo_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        client = AgentClient("http://test", http_client=http)
        reply = await client.ask("hello")
        assert reply == "echo: hello"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/_shared/a2a_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `a2a_app.py`**

```python
from a2a.server.apps import A2AStarletteApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.utils import new_agent_text_message
from a2a.types import AgentCard, AgentCapabilities, AgentSkill


class _HandlerExecutor(AgentExecutor):
    def __init__(self, handler):
        self._handler = handler

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        text = context.get_user_input()
        reply = await self._handler(text)
        await event_queue.enqueue_event(new_agent_text_message(reply))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise NotImplementedError


def build_agent_app(*, name: str, description: str, url: str, handler):
    card = AgentCard(
        name=name, description=description, url=url, version="0.1.0",
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text"], default_output_modes=["text"],
        skills=[AgentSkill(id="default", name=name, description=description,
                           tags=["support"])],
    )
    handler_obj = DefaultRequestHandler(
        agent_executor=_HandlerExecutor(handler), task_store=InMemoryTaskStore())
    return A2AStarletteApplication(agent_card=card, http_handler=handler_obj).build()
```

> The exact import paths / Agent Card field names are version-sensitive in `a2a-sdk`. Validate against the installed version and the official `a2aproject/a2a-samples` "helloworld" server; adjust imports to match, keeping the `build_agent_app` signature stable.

- [ ] **Step 4: Write `a2a_client.py`**

```python
import httpx
from a2a.client import A2AClient
from a2a.types import SendMessageRequest, MessageSendParams


class AgentClient:
    def __init__(self, base_url: str, http_client: httpx.AsyncClient | None = None):
        self._base_url = base_url
        self._http = http_client

    async def ask(self, text: str) -> str:
        http = self._http or httpx.AsyncClient(base_url=self._base_url)
        client = await A2AClient.get_client_from_agent_card_url(http, self._base_url)
        req = SendMessageRequest(params=MessageSendParams(
            message={"role": "user", "parts": [{"kind": "text", "text": text}]}))
        resp = await client.send_message(req)
        return _extract_text(resp)


def _extract_text(resp) -> str:
    # Walk the A2A response to the first text part. Shape is version-dependent;
    # validate against a2a-samples and adjust this extractor only.
    msg = resp.root.result if hasattr(resp, "root") else resp.result
    parts = getattr(msg, "parts", None) or msg["parts"]
    for p in parts:
        text = getattr(p, "text", None) or (p.get("text") if isinstance(p, dict) else None)
        if text:
            return text
    raise ValueError("no text part in A2A response")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/_shared/a2a_test.py -v`
Expected: 2 passed. Iterate on import paths / response extraction against the installed `a2a-sdk` until green.

- [ ] **Step 6: Commit**

```bash
git add services/_shared/a2a_app.py services/_shared/a2a_client.py services/_shared/a2a_test.py
git commit -m "feat(shared): A2A server/client wrappers around a2a-sdk"
```

---

### Task 7: tech-support-agent service (LangGraph + kb-mcp + LLM)

**Files:**
- Create: `services/tech_support_agent/__init__.py`, `services/tech_support_agent/graph.py`, `services/tech_support_agent/app.py`, `services/tech_support_agent/main.py`
- Test: `services/tech_support_agent/graph_test.py`

**Interfaces:**
- Consumes: `McpToolClient` (Task 5), `LLMClient`/`FakeLLMClient` (Task 3), `build_agent_app` (Task 6), `init_telemetry` (Task 2).
- Produces:
  - `graph.build_handler(*, mcp: McpToolClient, llm: LLMClient, model: str) -> Callable[[str], Awaitable[str]]` — a handler that: (1) calls kb-mcp `search_knowledge_base`, (2) builds a grounded prompt from the hits, (3) calls the LLM, (4) returns the answer. Wrapped in an `invoke_agent` span with `gen_ai.agent.name="tech-support-agent"`.
  - `app.create_app(...) -> ASGIApp` and `main.py` runnable entrypoint reading config from env (`KB_MCP_URL`, `LLM_MODEL`, `TECH_SUPPORT_URL`).

- [ ] **Step 1: Write the failing test (fakes for MCP and LLM)**

`services/tech_support_agent/graph_test.py`:
```python
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.tech_support_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_handler_grounds_answer_and_emits_agent_span():
    exp = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exp))
    trace.set_tracer_provider(provider)

    mcp = _FakeMcp([{"id": "kb-1", "title": "Reset password", "text": "Go to settings."}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Go to settings to reset."),
                            model="claude-test")

    answer = await handler("how do I reset my password?")

    assert "settings" in answer.lower()
    names = [s.name for s in exp.get_finished_spans()]
    assert any(n == "invoke_agent tech-support-agent" for n in names)
    assert any(n == "chat claude-test" for n in names)  # LLM span nested under agent span
    agent_span = [s for s in exp.get_finished_spans()
                  if s.name == "invoke_agent tech-support-agent"][0]
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "tech-support-agent"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/tech_support_agent/graph_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `graph.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("tech-support-agent")
_SYSTEM = ("You are a technical support agent. Answer ONLY using the provided "
           "knowledge-base context. If the context is empty, say you don't know.")


def build_handler(*, mcp: McpToolClient, llm: LLMClient, model: str) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent tech-support-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "tech-support-agent")
            hits = await mcp.call_tool("search_knowledge_base", {"query": text})
            context = "\n\n".join(f"{h['title']}: {h['text']}" for h in (hits or []))
            prompt = f"Knowledge base context:\n{context}\n\nUser question: {text}"
            resp = await llm.chat(model=model, system=_SYSTEM, prompt=prompt)
            return resp.text
    return handler
```

> A LangGraph `StateGraph` may replace this linear handler in a later phase; Phase 1 keeps the loop explicit so the span structure is obvious. (Keeps Task scope tight; still satisfies the spec's "LangGraph internal loop" as a follow-up.)

- [ ] **Step 4: Write `app.py` and `main.py`**

`services/tech_support_agent/app.py`:
```python
import os
from services._shared.a2a_app import build_agent_app
from services._shared.llm import AnthropicLLMClient
from services._shared.mcp_client import McpToolClient
from services.tech_support_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["KB_MCP_URL"])
    llm = AnthropicLLMClient()
    model = os.getenv("LLM_MODEL", "claude-sonnet-4-5")
    handler = build_handler(mcp=mcp, llm=llm, model=model)
    return build_agent_app(
        name="tech-support-agent", description="Answers technical questions using the KB.",
        url=os.getenv("TECH_SUPPORT_URL", "http://localhost:9002"), handler=handler)
```
`services/tech_support_agent/main.py`:
```python
import os
import uvicorn
from services._shared.obs.telemetry import init_telemetry
from services.tech_support_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("tech-support-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9002")))
```
Add `uvicorn>=0.30` to `pyproject.toml` dependencies and `uv sync`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/tech_support_agent/graph_test.py -v`
Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add services/tech_support_agent pyproject.toml
git commit -m "feat(tech-support-agent): grounded KB answers via MCP + LLM, A2A-served"
```

---

### Task 8: triage-agent service (classify + delegate via A2A)

**Files:**
- Create: `services/triage_agent/__init__.py`, `services/triage_agent/router.py`, `services/triage_agent/app.py`, `services/triage_agent/main.py`
- Test: `services/triage_agent/router_test.py`

**Interfaces:**
- Consumes: `LLMClient` (Task 3), `AgentClient` (Task 6), telemetry.
- Produces:
  - `router.build_handler(*, llm: LLMClient, model: str, downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]` — classifies the inquiry into one of `downstreams` keys via the LLM, emits `invoke_agent triage-agent` span with the chosen route as attribute `gen_ai.agent.name` plus a custom `support.route` attribute, then delegates via the chosen `AgentClient.ask` and returns its reply. In Phase 1 `downstreams` has a single key `"tech"`.

- [ ] **Step 1: Write the failing test**

`services/triage_agent/router_test.py`:
```python
from services._shared.llm import FakeLLMClient
from services.triage_agent.router import build_handler


class _FakeAgent:
    def __init__(self, reply): self._reply = reply
    async def ask(self, text): return self._reply


async def test_triage_delegates_to_classified_route():
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"),  # classifier returns a route key
        model="claude-test",
        downstreams={"tech": _FakeAgent("resolved by tech support")})
    answer = await handler("my webhook returns 500")
    assert answer == "resolved by tech support"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `router.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.llm import LLMClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("triage-agent")


def build_handler(*, llm: LLMClient, model: str,
                  downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]:
    routes = ", ".join(downstreams)
    system = (f"Classify the support request into exactly one route key from: {routes}. "
              "Reply with only the route key, nothing else.")

    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            resp = await llm.chat(model=model, system=system, prompt=text)
            route = resp.text.strip().lower()
            if route not in downstreams:
                route = next(iter(downstreams))  # fallback to first route
            span.set_attribute("support.route", route)
            return await downstreams[route].ask(text)
    return handler
```

- [ ] **Step 4: Write `app.py` and `main.py`**

`services/triage_agent/app.py`:
```python
import os
from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import AnthropicLLMClient
from services.triage_agent.router import build_handler


def create_app():
    downstreams = {"tech": AgentClient(os.environ["TECH_SUPPORT_URL"])}
    handler = build_handler(
        llm=AnthropicLLMClient(),
        model=os.getenv("TRIAGE_LLM_MODEL", "claude-haiku-4-5-20251001"),
        downstreams=downstreams)
    return build_agent_app(
        name="triage-agent", description="Routes support requests to a specialist.",
        url=os.getenv("TRIAGE_URL", "http://localhost:9001"), handler=handler)
```
`services/triage_agent/main.py`:
```python
import os
import uvicorn
from services._shared.obs.telemetry import init_telemetry
from services.triage_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("triage-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9001")))
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add services/triage_agent
git commit -m "feat(triage-agent): LLM classification + A2A delegation to specialists"
```

---

### Task 9: frontend-api service (HTTP entrypoint → triage)

**Files:**
- Create: `services/frontend_api/__init__.py`, `services/frontend_api/app.py`, `services/frontend_api/main.py`
- Test: `services/frontend_api/app_test.py`

**Interfaces:**
- Consumes: `AgentClient` (Task 6), telemetry.
- Produces:
  - `app.create_app(triage: AgentClient) -> ASGIApp` — a Starlette app with `POST /inquiries` accepting `{"text": str}`, calling `triage.ask(text)`, returning `{"answer": str}`. This is the **root span** of every trace.

- [ ] **Step 1: Write the failing test**

`services/frontend_api/app_test.py`:
```python
import httpx
from services.frontend_api.app import create_app


class _FakeTriage:
    async def ask(self, text): return f"handled: {text}"


async def test_post_inquiry_returns_answer():
    app = create_app(triage=_FakeTriage())
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        resp = await http.post("/inquiries", json={"text": "help"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "handled: help"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/frontend_api/app_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `app.py` and `main.py`**

`services/frontend_api/app.py`:
```python
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("frontend-api")


def create_app(triage):
    async def inquiries(request):
        body = await request.json()
        with _tracer.start_as_current_span("POST /inquiries"):
            answer = await triage.ask(body["text"])
        return JSONResponse({"answer": answer})

    return Starlette(routes=[Route("/inquiries", inquiries, methods=["POST"])])
```
`services/frontend_api/main.py`:
```python
import os
import uvicorn
from services._shared.a2a_client import AgentClient
from services._shared.obs.telemetry import init_telemetry
from services.frontend_api.app import create_app

if __name__ == "__main__":
    init_telemetry("frontend-api")
    triage = AgentClient(os.environ["TRIAGE_URL"])
    uvicorn.run(create_app(triage), host="0.0.0.0", port=int(os.getenv("PORT", "9000")))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest services/frontend_api/app_test.py -v`
Expected: 1 passed.

- [ ] **Step 5: Commit**

```bash
git add services/frontend_api
git commit -m "feat(frontend-api): /inquiries entrypoint delegating to triage (root span)"
```

---

### Task 10: Observability stack + Docker Compose + end-to-end verification

**Files:**
- Create: `infra/docker-compose.yaml`, `infra/otel-collector-config.yaml`, `infra/Dockerfile`, `.env.example`
- Create: `scripts/send_inquiry.sh`
- Create: `docs/phase1-verification.md`

**Interfaces:**
- Consumes: all services + kb-mcp.
- Produces: a `docker compose up` that runs collector + `grafana/otel-lgtm` + kb-mcp + the three agent services, all exporting OTLP to the collector, which fans traces to Tempo (inside otel-lgtm). A script that posts an inquiry and a doc describing what to see in Grafana.

- [ ] **Step 1: Write `infra/otel-collector-config.yaml`**

```yaml
receivers:
  otlp:
    protocols:
      http: { endpoint: 0.0.0.0:4318 }
      grpc: { endpoint: 0.0.0.0:4317 }
processors:
  batch: {}
exporters:
  otlphttp/lgtm:
    endpoint: http://lgtm:4318
service:
  pipelines:
    traces:  { receivers: [otlp], processors: [batch], exporters: [otlphttp/lgtm] }
    metrics: { receivers: [otlp], processors: [batch], exporters: [otlphttp/lgtm] }
    logs:    { receivers: [otlp], processors: [batch], exporters: [otlphttp/lgtm] }
```

- [ ] **Step 2: Write `infra/Dockerfile`** (shared image for all Python services)

```dockerfile
FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml ./
COPY services ./services
COPY mcp_servers ./mcp_servers
RUN uv sync --no-dev
ENV OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
# command supplied per-service in compose
```

- [ ] **Step 3: Write `infra/docker-compose.yaml`** (pin tags)

```yaml
services:
  lgtm:
    image: grafana/otel-lgtm:0.8.1
    ports: ["3000:3000"]   # Grafana UI
  otel-collector:
    image: otel/opentelemetry-collector-contrib:0.110.0
    command: ["--config=/etc/otelcol/config.yaml"]
    volumes: ["./otel-collector-config.yaml:/etc/otelcol/config.yaml"]
    depends_on: [lgtm]
    ports: ["4318:4318"]
  kb-mcp:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "mcp_servers.kb_mcp.server"]
    environment: { FASTMCP_HOST: "0.0.0.0", FASTMCP_PORT: "8000" }
  tech-support-agent:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.tech_support_agent.main"]
    environment:
      KB_MCP_URL: "http://kb-mcp:8000/mcp"
      TECH_SUPPORT_URL: "http://tech-support-agent:9002"
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
    depends_on: [kb-mcp, otel-collector]
  triage-agent:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.triage_agent.main"]
    environment:
      TECH_SUPPORT_URL: "http://tech-support-agent:9002"
      TRIAGE_URL: "http://triage-agent:9001"
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
    depends_on: [tech-support-agent, otel-collector]
  frontend-api:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.frontend_api.main"]
    environment:
      TRIAGE_URL: "http://triage-agent:9001"
    ports: ["9000:9000"]
    depends_on: [triage-agent, otel-collector]
```
`.env.example`:
```
ANTHROPIC_API_KEY=sk-ant-...
```

- [ ] **Step 4: Write `scripts/send_inquiry.sh`**

```bash
#!/usr/bin/env bash
set -euo pipefail
curl -s http://localhost:9000/inquiries \
  -H 'content-type: application/json' \
  -d '{"text": "How do I reset my password?"}' | tee /dev/stderr
```

- [ ] **Step 5: Bring the stack up and run the end-to-end check**

Run:
```bash
cp infra/.env.example infra/.env   # then edit ANTHROPIC_API_KEY
docker compose -f infra/docker-compose.yaml --env-file infra/.env up --build -d
sleep 25
bash scripts/send_inquiry.sh
```
Expected: a JSON `{"answer": "..."}` mentioning password-reset steps.

- [ ] **Step 6: Verify the distributed trace in Grafana**

Open `http://localhost:3000` → Explore → Tempo → search recent traces. Confirm ONE trace contains spans, in parent→child order:
`POST /inquiries` (frontend-api) → A2A client/server spans → `invoke_agent triage-agent` → `chat <model>` → A2A spans → `invoke_agent tech-support-agent` → `execute_tool search_knowledge_base` (`mcp.method.name=tools/call`) → `chat <model>` (`gen_ai.provider.name`, `gen_ai.usage.*`).
Record findings (and any propagation gaps) in `docs/phase1-verification.md`.

- [ ] **Step 7: Commit**

```bash
git add infra scripts docs/phase1-verification.md
git commit -m "feat(infra): compose stack + collector + e2e distributed-trace verification"
```

---

## Self-Review

**Spec coverage (Phase 1 scope only):**
- Independent A2A services + cross-service trace propagation → Tasks 6, 8, 9, 10 (verified in Task 10 Step 6). ✓
- MCP tool server + MCP attributes → Tasks 4, 5. ✓
- GenAI semantic-convention attributes on LLM spans → Task 3 (asserted), surfaced in Task 10. ✓
- OTel Collector fan-out + Grafana visualization → Task 10. ✓ (Langfuse/Phoenix dual-export is **Phase 3**, intentionally out of scope here.)
- Thin services / shared instrumentation lib → `services/_shared/` across Tasks 2–6. ✓
- `gen_ai.provider.name` (not `gen_ai.system`), content-capture opt-in, version pinning, OTLP/HTTP → Global Constraints + Tasks 2, 3. ✓
- Out of Phase 1 (correctly deferred): Kong AI Gateway (Phase 2), billing/returns/escalation agents + remaining MCP servers (Phase 2), Langfuse/Phoenix + metrics dashboards (Phase 3), seeded problems + evals (Phase 4).

**Placeholder scan:** No "TBD"/"add error handling"/"similar to Task N". The three SDK-shape notes (Tasks 4, 5, 6) are explicit *validation steps against a pinned installed version*, with concrete code given — not deferred work.

**Type consistency:** `McpToolClient.call_tool`, `LLMClient.chat(model/system/prompt)`, `LLMResponse` fields, `AgentClient.ask`, `build_agent_app(name/description/url/handler)`, and `build_handler` signatures are used identically across Tasks 3–9. Attribute constants referenced by the same names from `attributes.py` throughout.

## Notes for the executor

- The single biggest risk is `a2a-sdk` / `mcp` API drift. Build Tasks 5 and 6 (the wrappers) **first and carefully**, validating against the official `a2aproject/a2a-samples` and the `mcp` README for the exact installed version. Once green, Tasks 7–9 are pure application logic against stable in-repo interfaces.
- Keep message-content capture OFF for the Task 10 run (default). Demonstrating opt-in capture belongs to the observability chapters, not Phase 1 plumbing.
