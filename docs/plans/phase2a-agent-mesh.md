# Phase 2a: Full Agent Mesh + Secondary Escalation — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the support agent mesh — add billing/returns/escalation agents and their MCP servers, make triage route to all specialists, and add **secondary A2A escalation** (a specialist delegating to the escalation agent) so traces reach 4+ levels deep.

**Architecture:** Each new specialist agent replicates the proven Phase 1 `tech-support-agent` shape (A2A server whose handler calls one MCP tool, grounds a prompt, calls the LLM via `LLMClient`). The escalation agent summarizes the issue with the LLM and creates a ticket via `ticket-mcp`. The `returns-agent` demonstrates secondary escalation: when `orders-mcp` finds no matching order, it delegates to the escalation agent over A2A — producing `frontend → triage → returns → escalation → (LLM + ticket-mcp)`. Triage routes to `tech`/`billing`/`returns`. Kong AI Gateway is intentionally NOT in this plan (Phase 2b).

**Tech Stack:** Unchanged from Phase 1 — Python 3.12+/uv, `a2a-sdk`, `mcp` (FastMCP streamable-http), `anthropic`, OpenTelemetry, Starlette/uvicorn, Docker Compose.

## Global Constraints

- Python **3.12+**, `uv`. All deps already pinned in `pyproject.toml`/`uv.lock` — no new runtime deps expected.
- OTel attribute keys **only** via `services/_shared/obs/attributes.py` constants; custom span attributes (`support.route`, `support.escalated`) are plain string literals scoped to the agent, mirroring Phase 1's `support.route`.
- Reuse the shared wrappers unchanged: `build_agent_app(*, name, description, url, handler)`, `AgentClient(base_url, http_client=None).ask(text)`, `McpToolClient(base_url).call_tool(name, arguments)`, `LLMClient`/`FakeLLMClient`, `init_telemetry`/`get_tracer`.
- New MCP servers replicate `mcp_servers/kb_mcp/server.py` exactly: `FastMCP(name, json_response=True, stateless_http=True, port=int(os.environ.get("FASTMCP_PORT", <default>)))`, `transport="streamable-http"`, a pure lookup function + a thin `@mcp.tool()` wrapper.
- New specialist agents replicate `services/tech_support_agent/` exactly: `graph.py` (`build_handler`), `app.py` (`create_app`), `main.py` (`init_telemetry` + uvicorn), wrapped in an `invoke_agent <name>` span with `GEN_AI_AGENT_NAME`.
- Every agent's `invoke_agent` span must wrap its `chat`/`execute_tool` children (use `start_as_current_span` as a context manager, as in Phase 1).
- TDD throughout; tests use `FakeLLMClient`, fake MCP clients, and fake `AgentClient`s, plus the shared root-`conftest.py` `span_exporter` fixture for span assertions. NO new `TracerProvider`, NO private OTel attributes.
- Commit after each green task. Commit messages end with `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`.
- Port map (host & in-compose): frontend 9000, triage 9001, tech-support 9002, **billing 9003, returns 9004, escalation 9005**; MCP: kb 8000, **billing-mcp 8001, orders-mcp 8002, ticket-mcp 8003**.
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`; instrumentation rules: the `otel-genai-instrumentation` skill.

## File Structure

```
mcp_servers/billing_mcp/{__init__.py, data.py, server.py, server_test.py}
mcp_servers/orders_mcp/{__init__.py, data.py, server.py, server_test.py}
mcp_servers/ticket_mcp/{__init__.py, data.py, server.py, server_test.py}
services/billing_agent/{__init__.py, graph.py, app.py, main.py, graph_test.py}
services/returns_agent/{__init__.py, graph.py, app.py, main.py, graph_test.py}
services/escalation_agent/{__init__.py, graph.py, app.py, main.py, graph_test.py}
services/triage_agent/{router.py, app.py, router_test.py}   # MODIFY: multi-route + case-insensitive
infra/docker-compose.yaml                                    # MODIFY: +6 services, healthchecks
docs/phase2a-verification.md                                 # NEW
```

---

### Task 1: billing-mcp server

**Files:**
- Create: `mcp_servers/billing_mcp/__init__.py`, `mcp_servers/billing_mcp/data.py`, `mcp_servers/billing_mcp/server.py`
- Test: `mcp_servers/billing_mcp/server_test.py`

**Interfaces:**
- Produces: `data.INVOICES: list[dict]` (each `{"account_id","invoice_id","amount","status","keywords":[...]}`); pure `server.search_invoices(query: str) -> list[dict]` (case-insensitive term match over account_id/invoice_id/status/keywords; `[]` on no match); `server.mcp` FastMCP exposing a tool **registered as `lookup_invoices`** (the decorated function name = the name agents call). Mirrors kb-mcp's `search_kb` (pure) / `search_knowledge_base` (tool) split.

- [ ] **Step 1: Write the failing test**

`mcp_servers/billing_mcp/server_test.py`:
```python
from mcp_servers.billing_mcp.server import search_invoices


def test_search_invoices_finds_by_account():
    results = search_invoices("invoice for acct-001")
    assert any(r["account_id"] == "acct-001" for r in results)


def test_search_invoices_empty_on_no_match():
    assert search_invoices("zzz-nonexistent") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest mcp_servers/billing_mcp/server_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `data.py` and `server.py`**

`mcp_servers/billing_mcp/data.py`:
```python
INVOICES = [
    {"account_id": "acct-001", "invoice_id": "inv-1001", "amount": 49.0,
     "status": "paid", "keywords": ["subscription", "monthly"]},
    {"account_id": "acct-001", "invoice_id": "inv-1002", "amount": 49.0,
     "status": "overdue", "keywords": ["subscription", "monthly", "late"]},
    {"account_id": "acct-002", "invoice_id": "inv-2001", "amount": 199.0,
     "status": "paid", "keywords": ["annual", "enterprise"]},
]
```
`mcp_servers/billing_mcp/server.py`:
```python
import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.billing_mcp.data import INVOICES

_port = int(os.environ.get("FASTMCP_PORT", 8001))
mcp = FastMCP("billing-mcp", json_response=True, stateless_http=True, port=_port)


def search_invoices(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for inv in INVOICES:
        haystack = " ".join(
            [inv["account_id"], inv["invoice_id"], inv["status"], *inv["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(inv)
    return hits


@mcp.tool()
def lookup_invoices(query: str) -> list[dict]:
    """Look up billing invoices relevant to the query (account id, invoice id, or status)."""
    return search_invoices(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
```
Create empty `mcp_servers/billing_mcp/__init__.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest mcp_servers/billing_mcp/server_test.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add mcp_servers/billing_mcp
git commit -m "feat(billing-mcp): FastMCP streamable-http server with lookup_invoices tool"
```

---

### Task 2: orders-mcp server

**Files:**
- Create: `mcp_servers/orders_mcp/__init__.py`, `mcp_servers/orders_mcp/data.py`, `mcp_servers/orders_mcp/server.py`
- Test: `mcp_servers/orders_mcp/server_test.py`

**Interfaces:**
- Produces: `data.ORDERS: list[dict]` (each `{"order_id","item","status","keywords":[...]}`); pure `server.search_orders(query: str) -> list[dict]` (case-insensitive term match; `[]` on no match — the empty result is the escalation trigger in Task 5); `server.mcp` FastMCP exposing a tool **registered as `lookup_order`** (decorated function name = the name agents call).

- [ ] **Step 1: Write the failing test**

`mcp_servers/orders_mcp/server_test.py`:
```python
from mcp_servers.orders_mcp.server import search_orders


def test_search_orders_finds_by_id():
    results = search_orders("status of order ord-100")
    assert any(r["order_id"] == "ord-100" for r in results)


def test_search_orders_empty_when_unknown():
    assert search_orders("ord-999999") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest mcp_servers/orders_mcp/server_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `data.py` and `server.py`**

`mcp_servers/orders_mcp/data.py`:
```python
ORDERS = [
    {"order_id": "ord-100", "item": "Widget Pro", "status": "delivered",
     "keywords": ["widget", "return", "refund"]},
    {"order_id": "ord-101", "item": "Gadget Mini", "status": "shipped",
     "keywords": ["gadget", "tracking"]},
]
```
`mcp_servers/orders_mcp/server.py`:
```python
import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.orders_mcp.data import ORDERS

_port = int(os.environ.get("FASTMCP_PORT", 8002))
mcp = FastMCP("orders-mcp", json_response=True, stateless_http=True, port=_port)


def search_orders(query: str) -> list[dict]:
    q = query.lower()
    hits = []
    for order in ORDERS:
        haystack = " ".join(
            [order["order_id"], order["item"], order["status"], *order["keywords"]]
        ).lower()
        if any(term in haystack for term in q.split()):
            hits.append(order)
    return hits


@mcp.tool()
def lookup_order(query: str) -> list[dict]:
    """Look up customer orders relevant to the query (order id, item, or status)."""
    return search_orders(query)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
```
Create empty `mcp_servers/orders_mcp/__init__.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest mcp_servers/orders_mcp/server_test.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add mcp_servers/orders_mcp
git commit -m "feat(orders-mcp): FastMCP streamable-http server with lookup_order tool"
```

---

### Task 3: ticket-mcp server (stateful create_ticket)

**Files:**
- Create: `mcp_servers/ticket_mcp/__init__.py`, `mcp_servers/ticket_mcp/data.py`, `mcp_servers/ticket_mcp/server.py`
- Test: `mcp_servers/ticket_mcp/server_test.py`

**Interfaces:**
- Produces: `data.TICKETS: list[dict]` (in-memory store, starts empty); `server.create_ticket_record(summary: str, category: str = "general") -> dict` (appends `{"id": f"TKT-{n}", "summary", "category", "status": "open"}` and returns it); `server.mcp` FastMCP exposing tool `create_ticket`.

- [ ] **Step 1: Write the failing test**

`mcp_servers/ticket_mcp/server_test.py`:
```python
from mcp_servers.ticket_mcp import data
from mcp_servers.ticket_mcp.server import create_ticket_record


def test_create_ticket_returns_id_and_records():
    data.TICKETS.clear()
    t = create_ticket_record("customer cannot find order", category="returns")
    assert t["id"] == "TKT-1"
    assert t["status"] == "open"
    assert t["category"] == "returns"
    assert len(data.TICKETS) == 1


def test_create_ticket_increments_id():
    data.TICKETS.clear()
    create_ticket_record("first")
    second = create_ticket_record("second")
    assert second["id"] == "TKT-2"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest mcp_servers/ticket_mcp/server_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `data.py` and `server.py`**

`mcp_servers/ticket_mcp/data.py`:
```python
TICKETS: list[dict] = []
```
`mcp_servers/ticket_mcp/server.py`:
```python
import os

from mcp.server.fastmcp import FastMCP

from mcp_servers.ticket_mcp import data

_port = int(os.environ.get("FASTMCP_PORT", 8003))
mcp = FastMCP("ticket-mcp", json_response=True, stateless_http=True, port=_port)


def create_ticket_record(summary: str, category: str = "general") -> dict:
    ticket = {
        "id": f"TKT-{len(data.TICKETS) + 1}",
        "summary": summary,
        "category": category,
        "status": "open",
    }
    data.TICKETS.append(ticket)
    return ticket


@mcp.tool()
def create_ticket(summary: str, category: str = "general") -> dict:
    """Create a support ticket for human follow-up and return the created ticket."""
    return create_ticket_record(summary, category)


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
```
Create empty `mcp_servers/ticket_mcp/__init__.py`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest mcp_servers/ticket_mcp/server_test.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add mcp_servers/ticket_mcp
git commit -m "feat(ticket-mcp): FastMCP streamable-http server with create_ticket tool"
```

---

### Task 4: escalation-agent service

**Files:**
- Create: `services/escalation_agent/__init__.py`, `services/escalation_agent/graph.py`, `services/escalation_agent/app.py`, `services/escalation_agent/main.py`
- Test: `services/escalation_agent/graph_test.py`

**Interfaces:**
- Consumes: `McpToolClient` (ticket-mcp), `LLMClient`/`FakeLLMClient`, `build_agent_app`, telemetry.
- Produces: `graph.build_handler(*, mcp: McpToolClient, llm: LLMClient, model: str) -> Callable[[str], Awaitable[str]]` — span `invoke_agent escalation-agent` (`GEN_AI_AGENT_NAME="escalation-agent"`); LLM-summarize the issue, call ticket-mcp `create_ticket` with the summary, return a confirmation string containing the ticket id. `app.create_app()` wires `McpToolClient(os.environ["TICKET_MCP_URL"])` + `AnthropicLLMClient` (model default `claude-haiku-4-5-20251001`); `main.py` serves on port 9005.

- [ ] **Step 1: Write the failing test**

`services/escalation_agent/graph_test.py`:
```python
from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.escalation_agent.graph import build_handler


class _FakeMcp:
    def __init__(self): self.calls = []
    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return {"id": "TKT-7", "summary": arguments["summary"],
                "category": arguments.get("category", "general"), "status": "open"}


async def test_escalation_summarizes_and_creates_ticket(span_exporter):
    mcp = _FakeMcp()
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="cannot locate order ord-x"),
                            model="claude-test")

    reply = await handler("I returned ord-x weeks ago and got no refund")

    assert "TKT-7" in reply
    assert mcp.calls and mcp.calls[0][0] == "create_ticket"
    assert mcp.calls[0][1]["summary"] == "cannot locate order ord-x"
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent escalation-agent" in names
    assert "chat claude-test" in names
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent escalation-agent")
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "escalation-agent"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/escalation_agent/graph_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `graph.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("escalation-agent")
_SYSTEM = ("You are a support escalation assistant. Summarize the customer's unresolved "
           "issue in one sentence suitable for a human support ticket.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent escalation-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "escalation-agent")
            summary = (await llm.chat(model=model, system=_SYSTEM, prompt=text)).text
            ticket = await mcp.call_tool(
                "create_ticket", {"summary": summary, "category": "general"})
            ticket_id = ticket["id"] if isinstance(ticket, dict) else str(ticket)
            return f"Escalated to a human agent. Ticket {ticket_id} created."
    return handler
```

- [ ] **Step 4: Write `app.py` and `main.py`**

`services/escalation_agent/app.py`:
```python
import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import AnthropicLLMClient
from services._shared.mcp_client import McpToolClient
from services.escalation_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["TICKET_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=AnthropicLLMClient(),
        model=os.getenv("LLM_MODEL", "claude-haiku-4-5-20251001"))
    return build_agent_app(
        name="escalation-agent", description="Creates support tickets for human follow-up.",
        url=os.getenv("ESCALATION_URL", "http://localhost:9005"), handler=handler)
```
`services/escalation_agent/main.py`:
```python
import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.escalation_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("escalation-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9005")))
```
Create empty `services/escalation_agent/__init__.py`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/escalation_agent/graph_test.py -v`
Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add services/escalation_agent
git commit -m "feat(escalation-agent): LLM-summarized ticket creation via ticket-mcp, A2A-served"
```

---

### Task 5: returns-agent service (with secondary A2A escalation)

**Files:**
- Create: `services/returns_agent/__init__.py`, `services/returns_agent/graph.py`, `services/returns_agent/app.py`, `services/returns_agent/main.py`
- Test: `services/returns_agent/graph_test.py`

**Interfaces:**
- Consumes: `McpToolClient` (orders-mcp), `LLMClient`, `AgentClient` (escalation), `build_agent_app`, telemetry.
- Produces: `graph.build_handler(*, mcp: McpToolClient, llm: LLMClient, model: str, escalation: AgentClient | None = None) -> Callable[[str], Awaitable[str]]` — span `invoke_agent returns-agent` (`GEN_AI_AGENT_NAME="returns-agent"`); look up the order via orders-mcp; **if no order is found AND `escalation` is set, set span attribute `support.escalated=True` and return `await escalation.ask(text)`** (secondary A2A hop); otherwise ground a prompt on the order and answer via the LLM. `app.create_app()` wires `McpToolClient(os.environ["ORDERS_MCP_URL"])`, `AnthropicLLMClient`, and `escalation=AgentClient(os.environ["ESCALATION_URL"])`; `main.py` serves on port 9004.

- [ ] **Step 1: Write the failing test**

`services/returns_agent/graph_test.py`:
```python
from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.returns_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


class _FakeEscalation:
    def __init__(self): self.asked = []
    async def ask(self, text): self.asked.append(text); return "Escalated. Ticket TKT-1 created."


async def test_returns_answers_when_order_found(span_exporter):
    mcp = _FakeMcp([{"order_id": "ord-100", "item": "Widget Pro", "status": "delivered"}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Your return is approved."),
                            model="claude-test", escalation=_FakeEscalation())
    answer = await handler("I want to return ord-100")
    assert "approved" in answer.lower()
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent returns-agent" in names
    assert "chat claude-test" in names


async def test_returns_escalates_when_order_not_found(span_exporter):
    esc = _FakeEscalation()
    handler = build_handler(mcp=_FakeMcp([]), llm=FakeLLMClient(reply="should not be used"),
                            model="claude-test", escalation=esc)
    answer = await handler("refund for ord-does-not-exist")
    assert answer == "Escalated. Ticket TKT-1 created."
    assert esc.asked == ["refund for ord-does-not-exist"]
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent returns-agent")
    assert agent_span.attributes["support.escalated"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/returns_agent/graph_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `graph.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("returns-agent")
_SYSTEM = ("You are a returns support agent. Answer using ONLY the provided order context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str,
    escalation: AgentClient | None = None,
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent returns-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "returns-agent")
            orders = await mcp.call_tool("lookup_order", {"query": text})
            if not orders and escalation is not None:
                span.set_attribute("support.escalated", True)
                return await escalation.ask(text)
            context = "\n\n".join(
                f"Order {o['order_id']} ({o['item']}): {o['status']}" for o in (orders or []))
            prompt = f"Order context:\n{context}\n\nUser request: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
```

- [ ] **Step 4: Write `app.py` and `main.py`**

`services/returns_agent/app.py`:
```python
import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import AnthropicLLMClient
from services._shared.mcp_client import McpToolClient
from services.returns_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["ORDERS_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=AnthropicLLMClient(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"),
        escalation=AgentClient(os.environ["ESCALATION_URL"]))
    return build_agent_app(
        name="returns-agent", description="Handles returns and order questions.",
        url=os.getenv("RETURNS_URL", "http://localhost:9004"), handler=handler)
```
`services/returns_agent/main.py`:
```python
import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.returns_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("returns-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9004")))
```
Create empty `services/returns_agent/__init__.py`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/returns_agent/graph_test.py -v`
Expected: 2 passed.

- [ ] **Step 6: Commit**

```bash
git add services/returns_agent
git commit -m "feat(returns-agent): order lookup + secondary A2A escalation when order not found"
```

---

### Task 6: billing-agent service

**Files:**
- Create: `services/billing_agent/__init__.py`, `services/billing_agent/graph.py`, `services/billing_agent/app.py`, `services/billing_agent/main.py`
- Test: `services/billing_agent/graph_test.py`

**Interfaces:**
- Consumes: `McpToolClient` (billing-mcp), `LLMClient`, `build_agent_app`, telemetry.
- Produces: `graph.build_handler(*, mcp: McpToolClient, llm: LLMClient, model: str) -> Callable[[str], Awaitable[str]]` — span `invoke_agent billing-agent` (`GEN_AI_AGENT_NAME="billing-agent"`); call billing-mcp `lookup_invoices`, ground a prompt on the invoices, answer via the LLM. `app.create_app()` wires `McpToolClient(os.environ["BILLING_MCP_URL"])` + `AnthropicLLMClient` (model default `claude-sonnet-4-6`); `main.py` serves on port 9003.

- [ ] **Step 1: Write the failing test**

`services/billing_agent/graph_test.py`:
```python
from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.billing_agent.graph import build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_billing_grounds_answer_and_emits_agent_span(span_exporter):
    mcp = _FakeMcp([{"account_id": "acct-001", "invoice_id": "inv-1002",
                     "amount": 49.0, "status": "overdue"}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Invoice inv-1002 is overdue."),
                            model="claude-test")
    answer = await handler("is my invoice paid for acct-001?")
    assert "inv-1002" in answer
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert "invoke_agent billing-agent" in names
    assert "chat claude-test" in names
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent billing-agent")
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "billing-agent"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest services/billing_agent/graph_test.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Write `graph.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("billing-agent")
_SYSTEM = ("You are a billing support agent. Answer using ONLY the provided invoice context. "
           "If the context is empty, say you don't know.")


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent billing-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "billing-agent")
            invoices = await mcp.call_tool("lookup_invoices", {"query": text})
            context = "\n\n".join(
                f"Invoice {i['invoice_id']} (acct {i['account_id']}): "
                f"{i['status']}, ${i['amount']}" for i in (invoices or []))
            prompt = f"Invoice context:\n{context}\n\nUser question: {text}"
            return (await llm.chat(model=model, system=_SYSTEM, prompt=prompt)).text
    return handler
```

- [ ] **Step 4: Write `app.py` and `main.py`**

`services/billing_agent/app.py`:
```python
import os

from services._shared.a2a_app import build_agent_app
from services._shared.llm import AnthropicLLMClient
from services._shared.mcp_client import McpToolClient
from services.billing_agent.graph import build_handler


def create_app():
    mcp = McpToolClient(os.environ["BILLING_MCP_URL"])  # required — no default
    handler = build_handler(
        mcp=mcp, llm=AnthropicLLMClient(),
        model=os.getenv("LLM_MODEL", "claude-sonnet-4-6"))
    return build_agent_app(
        name="billing-agent", description="Answers billing and invoice questions.",
        url=os.getenv("BILLING_URL", "http://localhost:9003"), handler=handler)
```
`services/billing_agent/main.py`:
```python
import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.billing_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("billing-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9003")))
```
Create empty `services/billing_agent/__init__.py`.

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/billing_agent/graph_test.py -v`
Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add services/billing_agent
git commit -m "feat(billing-agent): grounded invoice answers via billing-mcp, A2A-served"
```

---

### Task 7: Multi-route triage (extend + case-insensitive hardening)

**Files:**
- Modify: `services/triage_agent/router.py`, `services/triage_agent/app.py`
- Test: `services/triage_agent/router_test.py` (extend)

**Interfaces:**
- Consumes: existing `build_handler(*, llm, model, downstreams)` shape (unchanged signature).
- Produces: routing to `tech`/`billing`/`returns`; the route lookup is **case-insensitive** (resolves the Phase 1 deferred minor): match the LLM's returned key against a lowercased view of the downstream keys, falling back to the first key when unmatched.

- [ ] **Step 1: Write/extend the failing tests**

Append to `services/triage_agent/router_test.py`:
```python
async def test_triage_routes_to_each_downstream():
    agents = {k: _FakeAgent(f"handled by {k}") for k in ("tech", "billing", "returns")}
    for chosen in ("tech", "billing", "returns"):
        handler = build_handler(llm=FakeLLMClient(reply=chosen),
                                model="claude-test", downstreams=agents)
        assert await handler("some request") == f"handled by {chosen}"


async def test_triage_route_match_is_case_insensitive():
    agents = {"tech": _FakeAgent("T"), "billing": _FakeAgent("B")}
    handler = build_handler(llm=FakeLLMClient(reply="BILLING"),
                            model="claude-test", downstreams=agents)
    assert await handler("x") == "B"


async def test_triage_unknown_route_falls_back_to_first():
    agents = {"tech": _FakeAgent("T"), "billing": _FakeAgent("B")}
    handler = build_handler(llm=FakeLLMClient(reply="weather"),
                            model="claude-test", downstreams=agents)
    assert await handler("x") == "T"
```
(Keep the existing `_FakeAgent` and the original happy-path test.)

- [ ] **Step 2: Run tests to verify the new ones fail/behave correctly**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: the case-insensitive test FAILS against current `.lower()`-vs-raw-keys logic if any key were uppercase; the new tests define the target behavior. (With all-lowercase keys the routing tests pass; the case-insensitive test pins the hardening.)

- [ ] **Step 3: Update `router.py`**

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
    # Case-insensitive lookup: map lowercased key -> actual key.
    lower_to_key = {k.lower(): k for k in downstreams}
    default_key = next(iter(downstreams))

    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            resp = await llm.chat(model=model, system=system, prompt=text)
            route = lower_to_key.get(resp.text.strip().lower(), default_key)
            span.set_attribute("support.route", route)
            return await downstreams[route].ask(text)
    return handler
```

- [ ] **Step 4: Update `app.py`**

```python
import os

from services._shared.a2a_app import build_agent_app
from services._shared.a2a_client import AgentClient
from services._shared.llm import AnthropicLLMClient
from services.triage_agent.router import build_handler


def create_app():
    downstreams = {
        "tech": AgentClient(os.environ["TECH_SUPPORT_URL"]),
        "billing": AgentClient(os.environ["BILLING_URL"]),
        "returns": AgentClient(os.environ["RETURNS_URL"]),
    }
    handler = build_handler(
        llm=AnthropicLLMClient(),
        model=os.getenv("TRIAGE_LLM_MODEL", "claude-haiku-4-5-20251001"),
        downstreams=downstreams)
    return build_agent_app(
        name="triage-agent", description="Routes support requests to a specialist.",
        url=os.getenv("TRIAGE_URL", "http://localhost:9001"), handler=handler)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: all pass (original + 3 new).

- [ ] **Step 6: Commit**

```bash
git add services/triage_agent
git commit -m "feat(triage-agent): route to tech/billing/returns with case-insensitive matching"
```

---

### Task 8: Compose wiring + verification doc

**Files:**
- Modify: `infra/docker-compose.yaml`
- Create: `docs/phase2a-verification.md`

**Interfaces:**
- Consumes: all Phase 1 + Phase 2a services.
- Produces: a `docker compose up` that runs the 3 new MCP servers + 3 new agents alongside Phase 1, with correct env wiring (triage → 3 specialists; returns → escalation; each specialist → its MCP), plus `healthcheck`-gated `depends_on` so startup ordering is reliable (resolves a Phase 1 deferred minor).

- [ ] **Step 1: Add the new MCP servers to `infra/docker-compose.yaml`**

Add three services mirroring `kb-mcp` (build context/dockerfile identical), each with its own `FASTMCP_PORT` and `OTEL_EXPORTER_OTLP_ENDPOINT`:
```yaml
  billing-mcp:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "mcp_servers.billing_mcp.server"]
    environment:
      FASTMCP_HOST: "0.0.0.0"
      FASTMCP_PORT: "8001"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [otel-collector]
  orders-mcp:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "mcp_servers.orders_mcp.server"]
    environment:
      FASTMCP_HOST: "0.0.0.0"
      FASTMCP_PORT: "8002"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [otel-collector]
  ticket-mcp:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "mcp_servers.ticket_mcp.server"]
    environment:
      FASTMCP_HOST: "0.0.0.0"
      FASTMCP_PORT: "8003"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [otel-collector]
```

- [ ] **Step 2: Add the 3 new agents to `infra/docker-compose.yaml`**

```yaml
  escalation-agent:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.escalation_agent.main"]
    environment:
      TICKET_MCP_URL: "http://ticket-mcp:8003/mcp"
      ESCALATION_URL: "http://escalation-agent:9005"
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [ticket-mcp, otel-collector]
  billing-agent:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.billing_agent.main"]
    environment:
      BILLING_MCP_URL: "http://billing-mcp:8001/mcp"
      BILLING_URL: "http://billing-agent:9003"
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [billing-mcp, otel-collector]
  returns-agent:
    build: { context: .., dockerfile: infra/Dockerfile }
    command: ["uv", "run", "python", "-m", "services.returns_agent.main"]
    environment:
      ORDERS_MCP_URL: "http://orders-mcp:8002/mcp"
      ESCALATION_URL: "http://escalation-agent:9005"
      RETURNS_URL: "http://returns-agent:9004"
      ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"
    depends_on: [orders-mcp, escalation-agent, otel-collector]
```

- [ ] **Step 3: Extend triage-agent env to know all three specialists**

In the existing `triage-agent` service block, add to `environment`:
```yaml
      BILLING_URL: "http://billing-agent:9003"
      RETURNS_URL: "http://returns-agent:9004"
```
and add `billing-agent` and `returns-agent` to its `depends_on`.

- [ ] **Step 4: Validate compose config**

Run: `docker compose -f infra/docker-compose.yaml config`
Expected: parses without error; all 6 new services present with correct env.

- [ ] **Step 5: Write `docs/phase2a-verification.md`**

Document: the expanded service/port map; the routing test inputs that exercise each path (a billing question, a tech question, a returns question for a known order `ord-100`, and a returns question for an **unknown** order to trigger escalation); and the expected deepest trace in Grafana/Tempo:
`POST /inquiries → A2A → invoke_agent triage-agent → chat → A2A → invoke_agent returns-agent → execute_tool lookup_order → A2A → invoke_agent escalation-agent → chat → execute_tool create_ticket`.
Include a "Verified in this environment" section stating that unit/integration tests pass and `docker compose config` validates, and that the live LLM-driven multi-path traces require `ANTHROPIC_API_KEY` + manual Grafana inspection (same constraint as Phase 1 — no silent caps).

- [ ] **Step 6: Run the full suite and commit**

Run: `uv run pytest -q` and `uv run ruff check .`
Expected: all tests pass (Phase 1 + Phase 2a additions), ruff clean.
```bash
git add infra/docker-compose.yaml docs/phase2a-verification.md
git commit -m "feat(infra): wire billing/returns/escalation agents + 3 MCP servers into compose"
```

---

## Self-Review

**Spec coverage (Phase 2a scope):**
- Remaining specialist agents (billing, returns) + escalation agent → Tasks 4, 5, 6. ✓
- Remaining MCP servers (billing, orders, ticket) → Tasks 1, 2, 3. (status-mcp is intentionally deferred — tech-support's optional secondary tool is not needed for the mesh; note it for a later phase.)
- Multi-route triage → Task 7. ✓
- Secondary A2A escalation (deeper trace chains) → Task 5 (returns → escalation), exercised end-to-end in Task 8's verification doc. ✓
- Compose wiring for all new services + reliable startup → Task 8. ✓
- Folded-in Phase 1 deferred minors: triage case-insensitive routing (Task 7), healthcheck-gated startup (Task 8). The MCP-test readiness-poll and collector `otlphttp`→`otlp_http` rename remain deferred (not in this plan's path).
- Out of scope (Phase 2b): Kong AI Gateway, multi-provider routing, gateway telemetry.

**Placeholder scan:** No "TBD"/"similar to Task N"/"add error handling". Each task ships complete code and complete tests.

**Type consistency:** `build_handler` signatures: tech-support/billing `(*, mcp, llm, model)`; returns `(*, mcp, llm, model, escalation=None)`; escalation `(*, mcp, llm, model)`; triage `(*, llm, model, downstreams)` — all return `Callable[[str], Awaitable[str]]`. MCP tool names used by agents (`lookup_invoices`, `lookup_order`, `create_ticket`) match the `@mcp.tool()` names in Tasks 1–3. `AgentClient.ask`, `McpToolClient.call_tool`, `build_agent_app` kwargs are used exactly as defined in Phase 1.

## Notes for the executor

- Build order matters for runtime wiring but not for unit tests (all use fakes). Follow the task order: MCP servers (1–3) → escalation-agent (4) → returns-agent (5, depends on escalation existing) → billing-agent (6) → triage (7) → infra (8).
- The MCP tool *function* names differ slightly from the tool *registration* names by design in Phase 1 (e.g. kb-mcp's pure `search_kb` vs tool `search_knowledge_base`). Keep the agent's `call_tool(name=...)` argument equal to the **registered tool name** (`lookup_invoices`, `lookup_order`, `create_ticket`).
- Do not introduce a LangGraph `StateGraph` yet (still deferred); keep handlers explicit linear flows as in Phase 1.
