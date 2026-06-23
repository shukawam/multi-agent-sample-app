# Phase 4c: MCP Latency Spike Seeded Problem + Latency Budget Eval — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the third seeded problem in the improvement-cycle theme — an **MCP latency spike**. The kb-mcp tool gains an env-toggled injected delay (`SEED_MCP_LATENCY`); the elevated latency surfaces on the existing client-side `execute_tool` span duration (and end-to-end request time). A deterministic *latency-budget eval* (no API keys) measures budget breaches, and the observe → mitigate → re-measure loop is documented.

**Architecture:** Reuses the Phase 4a/4b fault-flag pattern but moves the fault into the **MCP server layer** for the first time. A shared async helper `faults.maybe_inject_latency()` sleeps `MCP_LATENCY_SECONDS` (default 2.0s) when `SEED_MCP_LATENCY` is on; kb-mcp's tool awaits it before searching. Unlike misrouting/hallucination (agent-side faults marked with `support.fault` on the agent span), the MCP latency is server-side and kb-mcp emits no span — so it shows up purely as an elevated `execute_tool` span duration in Tempo, a realistic *unlabeled* symptom the operator must investigate. The deterministic latency eval injects the delay in-process through the same shared helper and times the tech-support handler against a latency budget, so fault-on (breaches) vs fault-off (within budget) is shown without network or keys.

**Tech Stack:** No new deps. Reuses `faults`, kb-mcp, the tech-support handler, `FakeLLMClient`, and the `evals/` package.

## Global Constraints

- Seeded problems are toggled by **env flags only** (never hard-coded): `SEED_MCP_LATENCY` (truthy = on), with the delay amount in `MCP_LATENCY_SECONDS` (default `2.0`). Read at call time. Add `"mcp_latency"` to `faults.KNOWN_FAULTS`.
- The latency injection is a **shared async helper** `faults.maybe_inject_latency()` so kb-mcp (and later other MCP servers) and the eval all go through the same real mechanism.
- The fault is observed through **existing instrumentation only** — the client-side `execute_tool` span duration (Tempo). Do NOT add a new "fault" attribute on the client span: a slow dependency that doesn't announce itself is the intended teaching point. No new OTel attribute constants are needed.
- Keep kb-mcp's pure `search_kb(query)` unchanged and synchronous (its unit tests stay as-is). Only the `@mcp.tool()` path gains the awaited injection.
- The eval must run with **no API keys / no network**: a `LatentKbToolClient` calls the same kb tool body in-process (latency + search); `FakeLLMClient` supplies the answer. Use **small** injected delays in tests/CLI (so they're fast) with generous budget margins; the live default stays 2.0s (documented).
- TDD for code. `uv run pytest -q` and `uv run ruff check .` stay green.
- Reviews follow the `review-claude-implementation` skill (Japanese, findings-first).
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`. This reuses the Phase 4a/4b fault-flag + eval pattern; the eval targets request latency vs a budget.

## File Structure

```
services/_shared/faults.py             # MODIFY: KNOWN_FAULTS += "mcp_latency"; latency_seconds() + async maybe_inject_latency()
services/_shared/faults_test.py        # MODIFY: latency helper tests
mcp_servers/kb_mcp/server.py           # MODIFY: tool awaits maybe_inject_latency() before search (factor _kb_tool)
mcp_servers/kb_mcp/server_test.py      # MODIFY: _kb_tool returns hits (+ injection wiring)
evals/latency_golden.py                # NEW: small list of inquiries
evals/latent_kb.py                     # NEW: LatentKbToolClient (in-process latency + search)
evals/latency_runner.py                # NEW: run_latency_eval -> result
evals/latency_runner_test.py           # NEW
evals/run_latency_eval.py              # NEW: CLI
docs/phase4c-improvement-cycle.md      # NEW
```

---

### Task 1: Latency injection helper + kb-mcp tool delay

**Files:**
- Modify: `services/_shared/faults.py`, `services/_shared/faults_test.py`
- Modify: `mcp_servers/kb_mcp/server.py`, `mcp_servers/kb_mcp/server_test.py`

**Interfaces:**
- Produces:
  - `faults.KNOWN_FAULTS` includes `"mcp_latency"`.
  - `faults.latency_seconds() -> float` — `0.0` when `SEED_MCP_LATENCY` off, else `float(MCP_LATENCY_SECONDS or "2.0")`.
  - `faults.maybe_inject_latency()` (async) — `await asyncio.sleep(latency_seconds())` when > 0, else returns immediately.
  - `kb_mcp.server._kb_tool(query)` (async) — `await maybe_inject_latency()` then `search_kb(query)`; the `@mcp.tool()` `search_knowledge_base` delegates to it.

- [ ] **Step 1: Extend `faults.py`**

Add `import asyncio` at the top, add `"mcp_latency"` to `KNOWN_FAULTS`, and append:
```python
def latency_seconds() -> float:
    """Injected MCP latency in seconds (0 when the fault is off)."""
    if not is_fault_enabled("mcp_latency"):
        return 0.0
    return float(os.getenv("MCP_LATENCY_SECONDS", "2.0"))


async def maybe_inject_latency() -> None:
    """Sleep the configured injected latency when SEED_MCP_LATENCY is on."""
    seconds = latency_seconds()
    if seconds > 0:
        await asyncio.sleep(seconds)
```

- [ ] **Step 2: Write the failing faults tests**

Append to `services/_shared/faults_test.py`:
```python
import time


def test_latency_seconds_zero_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    assert faults.latency_seconds() == 0.0


def test_latency_seconds_reads_env(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.5")
    assert faults.latency_seconds() == 0.5


async def test_maybe_inject_latency_sleeps_when_enabled(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.05")
    start = time.monotonic()
    await faults.maybe_inject_latency()
    assert time.monotonic() - start >= 0.05


async def test_maybe_inject_latency_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    start = time.monotonic()
    await faults.maybe_inject_latency()
    assert time.monotonic() - start < 0.02
```

- [ ] **Step 3: Run faults tests to verify they fail**

Run: `uv run pytest services/_shared/faults_test.py -v`
Expected: FAIL (`latency_seconds`/`maybe_inject_latency` missing).

- [ ] **Step 4: Run faults tests to verify they pass (after Step 1)**

Run: `uv run pytest services/_shared/faults_test.py -v`
Expected: all pass.

- [ ] **Step 5: Inject the delay into kb-mcp's tool**

Edit `mcp_servers/kb_mcp/server.py`: import the helper and route the tool through `_kb_tool`:
```python
from services._shared.faults import maybe_inject_latency
```
Replace the `@mcp.tool()` definition with:
```python
async def _kb_tool(query: str) -> list[dict]:
    # Seeded latency spike (SEED_MCP_LATENCY): a slow data source. Surfaces on the
    # client-side execute_tool span duration — kb-mcp emits no span of its own.
    await maybe_inject_latency()
    return search_kb(query)


@mcp.tool()
async def search_knowledge_base(query: str) -> list[dict]:
    """Search the support knowledge base for articles relevant to the query."""
    return await _kb_tool(query)
```
(Keep the sync pure `search_kb` and everything else unchanged.)

- [ ] **Step 6: Extend kb-mcp server test**

Append to `mcp_servers/kb_mcp/server_test.py`:
```python
from mcp_servers.kb_mcp.server import _kb_tool


async def test_kb_tool_returns_hits_without_latency(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    results = await _kb_tool("password reset")
    assert any("password" in d["title"].lower() or "password" in d["text"].lower()
               for d in results)
```

- [ ] **Step 7: Run tests + commit**

Run: `uv run pytest services/_shared/faults_test.py mcp_servers/kb_mcp/server_test.py -v` (pass), then full suite `uv run pytest -q` and `uv run ruff check .`.
```bash
git add services/_shared/faults.py services/_shared/faults_test.py mcp_servers/kb_mcp/server.py mcp_servers/kb_mcp/server_test.py
git commit -m "feat(kb-mcp): SEED_MCP_LATENCY injected delay via shared maybe_inject_latency helper"
```

---

### Task 2: Deterministic latency-budget eval harness

**Files:**
- Create: `evals/latency_golden.py`, `evals/latent_kb.py`, `evals/latency_runner.py`, `evals/latency_runner_test.py`

**Interfaces:**
- Consumes: `tech_support_agent.graph.build_handler`, `kb_mcp.server._kb_tool`, `FakeLLMClient`, `faults`.
- Produces:
  - `latency_golden.LATENCY_GOLDEN: list[str]` — a small list (3) of in-KB inquiries.
  - `latent_kb.LatentKbToolClient` — `async def call_tool(self, name, arguments) -> list` returns `await _kb_tool(arguments["query"])` (so the real injected latency + search run in-process; matches `McpToolClient.call_tool` shape).
  - `latency_runner.LatencyEvalResult` dataclass: `total`, `budget_s`, `breaches`, `max_s`, `p95_s`, `slow: list[dict]` (`{"inquiry", "seconds"}`).
  - `latency_runner.run_latency_eval(*, handler, golden, budget_s) -> LatencyEvalResult` — times each handler call (`time.monotonic`), counts those exceeding `budget_s`.

- [ ] **Step 1: Write the failing test**

`evals/latency_runner_test.py`:
```python
from evals.latency_golden import LATENCY_GOLDEN
from evals.latency_runner import run_latency_eval
from evals.latent_kb import LatentKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 0.1


def _handler():
    return build_handler(mcp=LatentKbToolClient(),
                         llm=FakeLLMClient(reply="answer"), model="m")


def test_within_budget_when_no_latency(monkeypatch):
    monkeypatch.delenv("SEED_MCP_LATENCY", raising=False)
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET)
    assert result.breaches == 0
    assert result.max_s < _BUDGET


def test_breaches_budget_under_latency_spike(monkeypatch):
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "0.2")
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET)
    assert result.breaches == result.total
    assert result.max_s >= 0.2
    assert len(result.slow) == result.total
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest evals/latency_runner_test.py -v`
Expected: FAIL (`ModuleNotFoundError: evals.latency_golden`).

- [ ] **Step 3: Write the modules**

`evals/latency_golden.py`:
```python
# Inquiries used to measure end-to-end latency against a budget. In-KB phrasings
# so the tech-support handler runs the full retrieve-then-answer path.
LATENCY_GOLDEN = [
    "How do I reset my password?",
    "How do I configure a webhook?",
    "What is the API rate limit?",
]
```
`evals/latent_kb.py`:
```python
from mcp_servers.kb_mcp.server import _kb_tool


class LatentKbToolClient:
    """In-process kb tool client that runs the real injected latency + search.

    Matches McpToolClient.call_tool(name, arguments), so the tech-support handler
    incurs the same SEED_MCP_LATENCY delay the live MCP server would, with no network.
    """

    async def call_tool(self, name: str, arguments: dict) -> list:
        return await _kb_tool(arguments["query"])
```
`evals/latency_runner.py`:
```python
import time
from dataclasses import dataclass, field


@dataclass
class LatencyEvalResult:
    total: int
    budget_s: float
    breaches: int
    max_s: float
    p95_s: float
    slow: list[dict] = field(default_factory=list)


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_latency_eval(*, handler, golden, budget_s) -> LatencyEvalResult:
    """Time each inquiry through the handler; count latency-budget breaches."""
    import asyncio

    async def _run():
        durations = []
        slow = []
        for inquiry in golden:
            start = time.monotonic()
            await handler(inquiry)
            elapsed = time.monotonic() - start
            durations.append(elapsed)
            if elapsed > budget_s:
                slow.append({"inquiry": inquiry, "seconds": round(elapsed, 3)})
        return LatencyEvalResult(
            total=len(golden), budget_s=budget_s, breaches=len(slow),
            max_s=(max(durations) if durations else 0.0),
            p95_s=_percentile(durations, 95), slow=slow)

    return asyncio.run(_run())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest evals/latency_runner_test.py -v`
Expected: 2 passed (the spike test takes ~0.6s — 3 × 0.2s — which is acceptable).

> Note: like the other eval runners, `run_latency_eval` uses `asyncio.run`, so the runner tests are sync `def`. `evals` is already on `testpaths`.

- [ ] **Step 5: Run the full suite + commit**

Run: `uv run pytest -q` and `uv run ruff check .`.
```bash
git add evals/latency_golden.py evals/latent_kb.py evals/latency_runner.py evals/latency_runner_test.py
git commit -m "feat(evals): deterministic latency-budget eval (in-process injected MCP delay)"
```

---

### Task 3: Eval CLI + improvement-cycle doc

**Files:**
- Create: `evals/run_latency_eval.py`
- Create: `docs/phase4c-improvement-cycle.md`

**Interfaces:**
- Produces: `python -m evals.run_latency_eval [--fast | --slow]` printing p95/max + budget breaches + the slow inquiries; and the doc tying the seeded fault + eval into the observe → mitigate → re-measure loop.

- [ ] **Step 1: Write the CLI**

`evals/run_latency_eval.py`:
```python
"""Run the latency-budget eval (does the request stay within the latency budget?).

Deterministic (no keys), in-process injected MCP latency + FakeLLMClient:
    uv run python -m evals.run_latency_eval --fast   # no injected latency
    uv run python -m evals.run_latency_eval --slow   # SEED_MCP_LATENCY on
"""

import argparse
import os

from evals.latency_golden import LATENCY_GOLDEN
from evals.latency_runner import run_latency_eval
from evals.latent_kb import LatentKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET_S = 0.1
_DEMO_LATENCY_S = "0.2"   # small for a fast demo; the live default is 2.0s


def _handler():
    return build_handler(mcp=LatentKbToolClient(),
                         llm=FakeLLMClient(reply="answer based on context"), model="scripted")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--fast", action="store_true", help="no injected latency (default)")
    g.add_argument("--slow", action="store_true", help="enable SEED_MCP_LATENCY")
    args = p.parse_args()
    if args.slow:
        os.environ["SEED_MCP_LATENCY"] = "true"
        os.environ.setdefault("MCP_LATENCY_SECONDS", _DEMO_LATENCY_S)
    else:
        os.environ.pop("SEED_MCP_LATENCY", None)
    mode = "slow" if args.slow else "fast"
    result = run_latency_eval(handler=_handler(), golden=LATENCY_GOLDEN, budget_s=_BUDGET_S)
    print(f"mode={mode} budget={result.budget_s:.3f}s p95={result.p95_s:.3f}s "
          f"max={result.max_s:.3f}s breaches={result.breaches}/{result.total}")
    for s in result.slow:
        print(f"  SLOW (> budget): {s['seconds']}s :: {s['inquiry']}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-run the CLI (deterministic)**

Run:
```bash
uv run python -m evals.run_latency_eval --fast
uv run python -m evals.run_latency_eval --slow
```
Expected: `fast` → `breaches=0/3`, small p95/max, no SLOW lines; `slow` → `breaches=3/3`, p95/max ≥ 0.2s, 3 SLOW lines. Put the ACTUAL output into the doc.

- [ ] **Step 3: Write `docs/phase4c-improvement-cycle.md`**

Cover:
- **The seeded problem:** `SEED_MCP_LATENCY=true` (+ optional `MCP_LATENCY_SECONDS`, default 2.0s) on the **kb-mcp service** env makes the knowledge-base tool slow. Set it on the `kb-mcp` service to reproduce.
- **How it's observed (the contrast):** unlike misrouting/hallucination — agent-side faults that mark `support.fault` on the agent span — this fault lives in the MCP server, which emits no span. It surfaces only as an **elevated `execute_tool search_knowledge_base` span duration** in Tempo (sort/inspect by duration) and as longer end-to-end request time. A realistic *unlabeled* symptom: the trace shows where the time went, not a flag saying why.
- **The eval:** `evals/run_latency_eval`; budget breaches (requests exceeding `budget_s`) is the metric of merit. The eval injects the same `maybe_inject_latency` delay in-process and times the tech-support handler. Deterministic demo: `--fast` (0 breaches) vs `--slow` (all breach). Small delays are used for a fast demo; the live default is 2.0s.
- **The improvement loop:** baseline eval (within budget) → enable the latency spike → in Tempo the `execute_tool` spans for kb-mcp balloon and the eval breaches the budget → mitigate (e.g. a client-side timeout/retry budget in `McpToolClient`, caching, or removing the slow dependency) → re-run the eval to confirm latency returns within budget. The trace duration + the eval breach count are the before/after artifact.
- **Standard instrumentation only:** uses the `execute_tool` span durations already emitted (Phases 1–3b) plus the offline eval — no new backend or attribute.
- **Verified in this environment:** Task 1–2 tests pass (report the count); the deterministic CLI shows the fast-vs-slow budget gap. **Not verified (no keys):** the live stack's real `execute_tool` span durations under load and any real mitigation before/after (documented; a live run needs `docker compose up` + keys).
- Cross-reference Phase 4a (misrouting) and 4b (hallucination) — same fault-flag + eval pattern; this is the first MCP-layer fault and the first observed purely via span duration.

- [ ] **Step 4: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass (incl. latency helper + eval), ruff clean, compose valid.

- [ ] **Step 5: Commit**

```bash
git add evals/run_latency_eval.py docs/phase4c-improvement-cycle.md
git commit -m "feat(evals): latency-budget eval CLI + improvement-cycle doc (MCP latency observe→mitigate→re-measure)"
```

---

## Self-Review

**Spec coverage (this slice):**
- MCP latency spike seeded problem, env-toggleable, in the MCP server layer → Task 1 (`SEED_MCP_LATENCY` + `maybe_inject_latency` in kb-mcp). ✓
- Observed via existing instrumentation (the `execute_tool` span duration) — no new attribute → Task 1 + doc. ✓
- Deterministic latency-budget eval (breaches), no keys → Task 2 + CLI in Task 3. ✓
- Observe → mitigate → re-measure documented → Task 3. ✓
- Reuses the Phase 4a/4b fault-flag + eval pattern; out of scope: cost spike, retry storm, trace-context gap (later slices).

**Placeholder scan:** No "TBD". Every task ships complete code + tests. The eval injects the real `maybe_inject_latency` in-process (not a stub); the live network/real-MCP latency is documented (no keys here). Small delays in tests/CLI are an explicit speed choice with the live 2.0s default noted.

**Type consistency:** `maybe_inject_latency()` (async, no args) and `latency_seconds() -> float` used in kb-mcp + eval + tests. `_kb_tool(query) -> list[dict]` (async) used by the tool and `LatentKbToolClient`. `LatentKbToolClient.call_tool(name, arguments) -> list` matches `McpToolClient.call_tool` and what the tech-support handler calls. `run_latency_eval(*, handler, golden, budget_s) -> LatencyEvalResult`. `SEED_MCP_LATENCY`/`MCP_LATENCY_SECONDS` names identical across `faults.py`, kb-mcp, tests, CLI, doc.

## Notes for the executor

- The fault lives in the MCP server (kb-mcp tool); the observable is the client `execute_tool` span duration — there is intentionally NO `support.fault` marker on the client span (the slow dependency doesn't self-announce). Don't add one.
- Keep `search_kb` (pure, sync) and its existing tests unchanged; only the `@mcp.tool()` path becomes async and awaits the injection.
- Use small injected delays in tests/CLI (e.g. 0.2s) with a 0.1s budget so the suite stays fast and the off-case has a comfortable margin; the doc states the live default is 2.0s. Timing assertions use generous margins to avoid CI flakiness.
- Read the flag/amount at call time (inside `maybe_inject_latency`), consistent with 4a/4b, so a single process can toggle it and the CLI can set it in-process.
- No new deps, no LangGraph. Reuse `evals/` (already on `testpaths`).
