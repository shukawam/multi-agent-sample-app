# Phase 4d: Cost Bloat Seeded Problem + Token Budget Eval — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the fourth seeded problem in the improvement-cycle theme — **token cost bloat**. The tech-support agent gets an env-toggled prompt-bloat fault (`SEED_COST_BLOAT`) that stuffs the prompt with redundant context, inflating input tokens; this surfaces on the existing `gen_ai.usage.input_tokens` span attribute, the `gen_ai.client.token.usage` metric (Grafana), and Kong's `ai_llm_tokens_total`/`ai_llm_cost_total`. A deterministic *token-budget eval* (no API keys) measures budget breaches, and the observe → trim → re-measure loop is documented. This is the first slice whose primary observable is **metrics** (tokens/cost), not a trace attribute alone.

**Architecture:** Reuses the Phase 4a/4b/4c fault-flag pattern. A shared `faults.maybe_bloat_context(context)` pads the retrieved context (repeat + boilerplate) when `SEED_COST_BLOAT` is on; the tech-support handler bloats its context before building the prompt and marks `support.fault="cost_bloat"` on its agent span (agent-side fault, like misrouting/hallucination). With a real LLM the bloated prompt naturally raises `gen_ai.usage.input_tokens` and Kong token/cost metrics; for the deterministic eval, a `RecordingTokenLLMClient` sets `input_tokens = estimate_tokens(prompt)` and logs it, so the token-budget eval shows lean (within budget) vs bloated (breaches) without network or keys. This task also folds in a small fix to the deferred Phase 4c minor: `faults` gets safe numeric-env parsers so non-numeric `MCP_LATENCY_SECONDS`/`COST_BLOAT_REPEAT` fall back to the default instead of crashing.

**Tech Stack:** No new deps. Reuses `faults`, the tech-support handler, the OTel token metric/attribute layer (Phase 3b), and the `evals/` package.

## Global Constraints

- Seeded problems are toggled by **env flags only** (never hard-coded): `SEED_COST_BLOAT` (truthy = on), bloat amount in `COST_BLOAT_REPEAT` (default `20`). Read at call time. Add `"cost_bloat"` to `faults.KNOWN_FAULTS`.
- The bloat is a **shared helper** `faults.maybe_bloat_context(context: str) -> str` so the agent and the eval go through the same mechanism. The agent marks `support.fault="cost_bloat"` (constant `A.SUPPORT_FAULT`) on its span when the fault is active.
- Observed through **existing instrumentation**: `gen_ai.usage.input_tokens` (span, already set by `_set_genai_attrs`), `gen_ai.client.token.usage` metric (Phase 3b → Grafana "GenAI Client Metrics"), and Kong `ai_llm_tokens_total`/`ai_llm_cost_total` (Phase 3b → "Kong AI Gateway"). No new OTel attribute or metric is added.
- Keep the tech-support grounded/guard behavior from Phase 4b intact; the bloat only changes the context string size, not the abstain/answer decision.
- The eval must run with **no API keys / no network**: a `RecordingTokenLLMClient` sets `input_tokens = estimate_tokens(prompt)` (a chars-based heuristic) and logs each call; a scripted kb client supplies one hit so there is context to bloat.
- **Fold in the deferred Phase 4c minor:** add `faults._env_int(name, default)` and `faults._env_float(name, default)` that fall back to the default on `ValueError`; use `_env_float` in `latency_seconds()` and `_env_int` for `COST_BLOAT_REPEAT`.
- TDD for code. `uv run pytest -q` and `uv run ruff check .` stay green.
- Reviews follow the `review-claude-implementation` skill (Japanese, findings-first).
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`. Reuses the Phase 4a/4b/4c fault-flag + eval pattern; the eval targets input tokens vs a budget.

## File Structure

```
services/_shared/faults.py             # MODIFY: KNOWN_FAULTS += "cost_bloat"; maybe_bloat_context(); _env_int/_env_float; latency_seconds() uses _env_float
services/_shared/faults_test.py        # MODIFY: bloat + safe-parse tests
services/tech_support_agent/graph.py   # MODIFY: bloat the context + mark support.fault="cost_bloat"
services/tech_support_agent/graph_test.py # MODIFY: cost-bloat span marker test
evals/tokens.py                        # NEW: estimate_tokens(text)
evals/cost_golden.py                   # NEW: small list of in-KB inquiries
evals/token_llm.py                     # NEW: RecordingTokenLLMClient
evals/cost_runner.py                   # NEW: run_cost_eval -> result
evals/cost_runner_test.py              # NEW
evals/run_cost_eval.py                 # NEW: CLI
docs/phase4d-improvement-cycle.md      # NEW
```

---

### Task 1: Cost-bloat fault + safe env parsing + tech-support marker

**Files:**
- Modify: `services/_shared/faults.py`, `services/_shared/faults_test.py`
- Modify: `services/tech_support_agent/graph.py`, `services/tech_support_agent/graph_test.py`

**Interfaces:**
- Produces:
  - `faults.KNOWN_FAULTS` includes `"cost_bloat"`.
  - `faults._env_int(name, default) -> int` / `faults._env_float(name, default) -> float` — parse env, fall back to default on missing/invalid.
  - `faults.latency_seconds()` uses `_env_float("MCP_LATENCY_SECONDS", 2.0)` (no longer crashes on non-numeric).
  - `faults.maybe_bloat_context(context: str) -> str` — when `SEED_COST_BLOAT` on, returns a much larger string (the context repeated `COST_BLOAT_REPEAT` times plus verbose boilerplate); otherwise returns `context` unchanged.
  - `tech_support_agent.graph` bloats the context via `maybe_bloat_context` before building the prompt, and sets `support.fault="cost_bloat"` on the agent span when the fault is active.

- [ ] **Step 1: Add safe parsers + bloat helper to `faults.py`**

```python
def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def maybe_bloat_context(context: str) -> str:
    """Pad the prompt context with redundant text when SEED_COST_BLOAT is on.

    Simulates an agent that wastefully stuffs the prompt, inflating input tokens
    (visible on gen_ai.usage.input_tokens and Kong ai_llm_tokens_total).
    """
    if not is_fault_enabled("cost_bloat"):
        return context
    repeat = _env_int("COST_BLOAT_REPEAT", 20)
    boilerplate = (
        "Additional reference material (verbose, largely irrelevant to the question). "
    )
    return (context + "\n" + boilerplate) * max(1, repeat)
```
Change `latency_seconds()` to use `_env_float("MCP_LATENCY_SECONDS", 2.0)`, and add `"cost_bloat"` to `KNOWN_FAULTS`.

- [ ] **Step 2: Write the failing faults tests**

Append to `services/_shared/faults_test.py`:
```python
def test_maybe_bloat_context_noop_when_disabled(monkeypatch):
    monkeypatch.delenv("SEED_COST_BLOAT", raising=False)
    assert faults.maybe_bloat_context("ctx") == "ctx"


def test_maybe_bloat_context_inflates_when_enabled(monkeypatch):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "10")
    out = faults.maybe_bloat_context("ctx")
    assert len(out) > 10 * len("ctx")


def test_env_float_falls_back_on_non_numeric(monkeypatch):
    monkeypatch.setenv("MCP_LATENCY_SECONDS", "abc")
    monkeypatch.setenv("SEED_MCP_LATENCY", "true")
    assert faults.latency_seconds() == 2.0  # default, not a crash


def test_env_int_falls_back_on_non_numeric(monkeypatch):
    monkeypatch.setenv("COST_BLOAT_REPEAT", "xyz")
    assert faults._env_int("COST_BLOAT_REPEAT", 20) == 20
```

- [ ] **Step 3: Run faults tests (RED → after Step 1, GREEN)**

Run: `uv run pytest services/_shared/faults_test.py -v`
Expected: FAIL before Step 1 changes are complete, then all pass.

- [ ] **Step 4: Bloat the context in tech-support graph**

In `services/tech_support_agent/graph.py`, import `maybe_bloat_context` and `is_fault_enabled` (already imported), and in the answer path (after building `context` from hits, before the prompt string) add:
```python
            from services._shared.faults import maybe_bloat_context  # or top-level import
            context = maybe_bloat_context(context)
            if is_fault_enabled("cost_bloat"):
                span.set_attribute(A.SUPPORT_FAULT, "cost_bloat")
```
Place these so they apply to the grounded answer path (where the LLM is actually called). Keep the empty-hits guard / hallucination behavior from Phase 4b unchanged. (Prefer a top-level `from services._shared.faults import is_fault_enabled, maybe_bloat_context` import rather than inline.)

- [ ] **Step 5: Write the failing tech-support test**

Append to `services/tech_support_agent/graph_test.py`:
```python
async def test_cost_bloat_marks_span_and_enlarges_prompt(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "10")
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)

    captured = {}

    class _CapturingLLM:
        async def chat(self, *, model, system, prompt):
            from services._shared.llm import LLMResponse
            captured["prompt"] = prompt
            return LLMResponse(text="ok", model=model, input_tokens=0,
                               output_tokens=0, finish_reason="stop")

    mcp = _FakeMcp([{"id": "kb-1", "title": "T", "text": "short context"}])
    handler = build_handler(mcp=mcp, llm=_CapturingLLM(), model="m")
    await handler("a grounded question")

    assert len(captured["prompt"]) > 10 * len("short context")
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_FAULT] == "cost_bloat"
```

- [ ] **Step 6: Run tests + commit**

Run: `uv run pytest services/_shared/faults_test.py services/tech_support_agent/graph_test.py -v` (pass), then `uv run pytest -q` and `uv run ruff check .`.
```bash
git add services/_shared/faults.py services/_shared/faults_test.py services/tech_support_agent/graph.py services/tech_support_agent/graph_test.py
git commit -m "feat(tech-support): SEED_COST_BLOAT prompt bloat + safe numeric env parsing (fixes 4c minor)"
```

---

### Task 2: Deterministic token-budget eval harness

**Files:**
- Create: `evals/tokens.py`, `evals/cost_golden.py`, `evals/token_llm.py`, `evals/cost_runner.py`, `evals/cost_runner_test.py`

**Interfaces:**
- Consumes: `tech_support_agent.graph.build_handler`, `evals.scripted_kb.ScriptedKbToolClient` (Phase 4b), `faults`.
- Produces:
  - `tokens.estimate_tokens(text: str) -> int` — `max(1, len(text) // 4)` (rough heuristic; documented as an estimate).
  - `cost_golden.COST_GOLDEN: list[str]` — small list (3) of in-KB inquiries.
  - `token_llm.RecordingTokenLLMClient` (implements `LLMClient`) — `chat` sets `input_tokens = estimate_tokens(prompt)`, `output_tokens = 5`, appends `input_tokens` to `self.input_tokens_log`, returns an `LLMResponse`.
  - `cost_runner.CostEvalResult` dataclass: `total`, `token_budget`, `breaches`, `max_tokens`, `p95_tokens`, `expensive: list[dict]` (`{"inquiry", "tokens"}`).
  - `cost_runner.run_cost_eval(*, handler, golden, token_budget, token_log) -> CostEvalResult` — runs each inquiry through the handler (which calls the recording client once per inquiry), then reads `token_log` (aligned with golden order) to count budget breaches.

- [ ] **Step 1: Write the failing test**

`evals/cost_runner_test.py`:
```python
from evals.cost_golden import COST_GOLDEN
from evals.cost_runner import run_cost_eval
from evals.scripted_kb import ScriptedKbToolClient
from evals.token_llm import RecordingTokenLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 200
_ONE_HIT = [{"id": "kb-1", "title": "Doc", "text": "relevant context for the answer"}]


def _handler_and_log():
    llm = RecordingTokenLLMClient()
    kb = ScriptedKbToolClient({q: _ONE_HIT for q in COST_GOLDEN})
    handler = build_handler(mcp=kb, llm=llm, model="m")
    return handler, llm.input_tokens_log


def test_within_token_budget_when_lean(monkeypatch):
    monkeypatch.delenv("SEED_COST_BLOAT", raising=False)
    handler, log = _handler_and_log()
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=log)
    assert result.breaches == 0
    assert result.max_tokens < _BUDGET


def test_breaches_token_budget_when_bloated(monkeypatch):
    monkeypatch.setenv("SEED_COST_BLOAT", "true")
    monkeypatch.setenv("COST_BLOAT_REPEAT", "50")
    handler, log = _handler_and_log()
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=log)
    assert result.breaches == result.total
    assert len(result.expensive) == result.total
    assert result.max_tokens >= _BUDGET
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest evals/cost_runner_test.py -v`
Expected: FAIL (`ModuleNotFoundError: evals.tokens`).

- [ ] **Step 3: Write the modules**

`evals/tokens.py`:
```python
def estimate_tokens(text: str) -> int:
    """Rough token estimate (~4 chars/token). For deterministic eval only;
    the live system uses real provider token counts from the LLM response."""
    return max(1, len(text) // 4)
```
`evals/cost_golden.py`:
```python
COST_GOLDEN = [
    "How do I reset my password?",
    "How do I configure a webhook?",
    "What is the API rate limit?",
]
```
`evals/token_llm.py`:
```python
from evals.tokens import estimate_tokens
from services._shared.llm import LLMResponse


class RecordingTokenLLMClient:
    """Deterministic LLMClient that sets input_tokens from the prompt length and
    logs each call's input token count (no network). Lets the cost eval measure
    prompt bloat without a real provider."""

    def __init__(self):
        self.input_tokens_log: list[int] = []

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        tokens = estimate_tokens(prompt)
        self.input_tokens_log.append(tokens)
        return LLMResponse(text="answer", model=model, input_tokens=tokens,
                           output_tokens=5, finish_reason="stop")
```
`evals/cost_runner.py`:
```python
import asyncio
from dataclasses import dataclass, field


@dataclass
class CostEvalResult:
    total: int
    token_budget: int
    breaches: int
    max_tokens: int
    p95_tokens: int
    expensive: list[dict] = field(default_factory=list)


def _percentile(values, pct):
    if not values:
        return 0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, int(round((pct / 100) * (len(ordered) - 1))))
    return ordered[idx]


def run_cost_eval(*, handler, golden, token_budget, token_log) -> CostEvalResult:
    """Run each inquiry through the handler; read the recorded input tokens and
    count budget breaches. token_log is the RecordingTokenLLMClient's list."""
    token_log.clear()

    async def _run():
        for inquiry in golden:
            await handler(inquiry)

    asyncio.run(_run())
    tokens = list(token_log)
    expensive = [{"inquiry": golden[i], "tokens": tokens[i]}
                 for i in range(min(len(golden), len(tokens))) if tokens[i] > token_budget]
    return CostEvalResult(
        total=len(golden), token_budget=token_budget, breaches=len(expensive),
        max_tokens=(max(tokens) if tokens else 0),
        p95_tokens=_percentile(tokens, 95), expensive=expensive)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest evals/cost_runner_test.py -v`
Expected: 2 passed.

> Note: the runner test is sync `def` (run_cost_eval uses asyncio.run). `evals` is already on `testpaths`.

- [ ] **Step 5: Run the full suite + commit**

Run: `uv run pytest -q` and `uv run ruff check .`.
```bash
git add evals/tokens.py evals/cost_golden.py evals/token_llm.py evals/cost_runner.py evals/cost_runner_test.py
git commit -m "feat(evals): deterministic token-budget eval (prompt-bloat input token measurement)"
```

---

### Task 3: Eval CLI + improvement-cycle doc

**Files:**
- Create: `evals/run_cost_eval.py`
- Create: `docs/phase4d-improvement-cycle.md`

**Interfaces:**
- Produces: `python -m evals.run_cost_eval [--lean | --bloated]` printing token p95/max + budget breaches + the expensive inquiries; and the doc tying the seeded fault + eval into the observe → trim → re-measure loop.

- [ ] **Step 1: Write the CLI**

`evals/run_cost_eval.py`:
```python
"""Run the token-budget eval (does the request stay within the input-token budget?).

Deterministic (no keys), prompt-length token estimate + scripted KB:
    uv run python -m evals.run_cost_eval --lean      # no bloat
    uv run python -m evals.run_cost_eval --bloated    # SEED_COST_BLOAT on
"""

import argparse
import os

from evals.cost_golden import COST_GOLDEN
from evals.cost_runner import run_cost_eval
from evals.scripted_kb import ScriptedKbToolClient
from evals.token_llm import RecordingTokenLLMClient
from services.tech_support_agent.graph import build_handler

_BUDGET = 200
_ONE_HIT = [{"id": "kb-1", "title": "Doc", "text": "relevant context for the answer"}]


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--lean", action="store_true", help="no prompt bloat (default)")
    g.add_argument("--bloated", action="store_true", help="enable SEED_COST_BLOAT")
    args = p.parse_args()
    if args.bloated:
        os.environ["SEED_COST_BLOAT"] = "true"
    else:
        os.environ.pop("SEED_COST_BLOAT", None)
    mode = "bloated" if args.bloated else "lean"
    llm = RecordingTokenLLMClient()
    kb = ScriptedKbToolClient({q: _ONE_HIT for q in COST_GOLDEN})
    handler = build_handler(mcp=kb, llm=llm, model="scripted")
    result = run_cost_eval(handler=handler, golden=COST_GOLDEN,
                           token_budget=_BUDGET, token_log=llm.input_tokens_log)
    print(f"mode={mode} token_budget={result.token_budget} p95={result.p95_tokens} "
          f"max={result.max_tokens} breaches={result.breaches}/{result.total}")
    for e in result.expensive:
        print(f"  OVER BUDGET: {e['tokens']} tokens :: {e['inquiry']}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-run the CLI (deterministic)**

Run:
```bash
uv run python -m evals.run_cost_eval --lean
uv run python -m evals.run_cost_eval --bloated
```
Expected: `lean` → `breaches=0/3`, small p95/max, no OVER BUDGET lines; `bloated` → `breaches=3/3`, max ≥ 200, 3 OVER BUDGET lines. Put the ACTUAL output into the doc.

- [ ] **Step 3: Write `docs/phase4d-improvement-cycle.md`**

Cover:
- **The seeded problem:** `SEED_COST_BLOAT=true` (+ optional `COST_BLOAT_REPEAT`, default 20) on the tech-support-agent service env makes the agent stuff the prompt with redundant context, inflating input tokens.
- **How it's observed (metrics-first):** `gen_ai.usage.input_tokens` rises on the `chat` span (Tempo/Langfuse); the `gen_ai.client.token.usage` metric spikes on Grafana's "GenAI Client Metrics" dashboard; Kong's `ai_llm_tokens_total` and `ai_llm_cost_total` rise on "Kong AI Gateway". The agent span is also marked `support.fault="cost_bloat"` (agent-side fault, like misrouting/hallucination — contrast with the unlabeled MCP latency in 4c). This is the first slice whose primary observable is metrics (tokens → cost), not just a trace.
- **The eval:** `evals/run_cost_eval`; input tokens vs a budget; breaches is the metric of merit. The eval estimates tokens from prompt length (a heuristic for the deterministic demo); the live system uses real provider token counts. `--lean` (0 breaches) vs `--bloated` (all breach).
- **The improvement loop:** baseline eval (within budget) → enable the bloat → tokens/cost spike on the Grafana GenAI + Kong dashboards and `support.fault` appears in traces → trim the prompt (include only the relevant retrieved hits, drop boilerplate) → re-run the eval to confirm tokens drop back within budget. The token/cost metrics + the eval breach count are the before/after artifact.
- **Standard instrumentation only:** uses the token attribute/metric + Kong metrics already emitted (Phases 1–3b) plus the offline eval — no new backend, attribute, or metric.
- **Verified in this environment:** Task 1–2 tests pass (report the count); the deterministic CLI shows the lean-vs-bloated budget gap. **Not verified (no keys):** real provider token counts / Kong `ai_llm_cost_total` under load and a real prompt-trim before/after (documented; a live run needs Kong + keys; see `docs/phase3b-verification.md` for the dashboards and `README.md` for running the stack).
- Cross-reference Phase 4a/4b/4c — same fault-flag + eval pattern; this is the cost/metrics slice.

- [ ] **Step 4: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass (incl. bloat + safe-parse + cost eval), ruff clean, compose valid.

- [ ] **Step 5: Commit**

```bash
git add evals/run_cost_eval.py docs/phase4d-improvement-cycle.md
git commit -m "feat(evals): token-budget eval CLI + improvement-cycle doc (cost bloat observe→trim→re-measure)"
```

---

## Self-Review

**Spec coverage (this slice):**
- Cost bloat seeded problem, env-toggleable, agent-side, observable → Task 1 (`SEED_COST_BLOAT`, `maybe_bloat_context`, `support.fault` + inflated `gen_ai.usage.input_tokens`). ✓
- Observed via existing token attribute/metric + Kong cost metrics → Task 1 + doc; no new attribute/metric. ✓
- Deterministic token-budget eval (breaches), no keys → Task 2 + CLI in Task 3. ✓
- Observe → trim → re-measure documented on metrics → Task 3. ✓
- Folds in the deferred Phase 4c minor (safe numeric env parsing) → Task 1. ✓
- Reuses the Phase 4a/4b/4c fault-flag + eval pattern; out of scope: retry storm, trace-context gap (later slices).

**Placeholder scan:** No "TBD". Every task ships complete code + tests. `estimate_tokens` is an explicit heuristic for the deterministic eval (documented); the live path uses real provider token counts. No stub.

**Type consistency:** `maybe_bloat_context(context: str) -> str` used in graph + eval-adjacent tests. `RecordingTokenLLMClient.chat(*, model, system, prompt) -> LLMResponse` matches the `LLMClient` protocol; `input_tokens_log` read by `run_cost_eval`. `run_cost_eval(*, handler, golden, token_budget, token_log) -> CostEvalResult`. `ScriptedKbToolClient` reused from Phase 4b. `SEED_COST_BLOAT`/`COST_BLOAT_REPEAT` names identical across `faults.py`, graph, tests, CLI, doc. `_env_float`/`_env_int` used in `latency_seconds()` and bloat.

## Notes for the executor

- The bloat is agent-side (tech-support prompt) and DOES mark `support.fault="cost_bloat"` — unlike the MCP latency in 4c (server-side, unmarked). Both points are made in the doc as an observability contrast.
- Keep the Phase 4b grounded/guard behavior intact: only the grounded answer path bloats the context (the empty-hits guard still abstains without an LLM call; bloat is irrelevant there).
- The eval reads `input_tokens_log` from the RecordingTokenLLMClient; `run_cost_eval` clears the log at the start so repeated runs are clean. The handler calls the LLM exactly once per in-KB inquiry, so the log aligns with golden order.
- Read flags/amounts at call time (inside `maybe_bloat_context`), consistent with 4a–4c.
- The safe-parse helpers (`_env_float`/`_env_int`) also fix the deferred Phase 4c `MCP_LATENCY_SECONDS` ValueError minor — keep `latency_seconds()` switched to `_env_float`.
- No new deps, no LangGraph. Reuse `evals/` (already on `testpaths`).
