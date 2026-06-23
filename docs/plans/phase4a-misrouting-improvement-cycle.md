# Phase 4a: Misrouting Seeded Problem + Deterministic Routing Eval — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show the improvement cycle on real instrumentation. Seed one observable failure mode — **triage misrouting** — behind a config flag, add a **deterministic routing-accuracy eval harness** (golden set + scripted LLM, no API keys needed), and document the observe → hypothesize → improve → re-measure loop using the traces/metrics we already emit.

**Architecture:** A small fault-flag helper (`services/_shared/faults.py`) makes seeded problems env-toggleable (never hard-coded). The triage router is refactored to expose a reusable `build_classifier` (route decision, separate from A2A delegation); when the misrouting fault is on it uses a degraded system prompt and marks the active fault on the span (`support.fault`). The eval harness (`evals/`) runs a golden set of inquiries through a classifier and computes routing accuracy; a `ScriptedLLMClient` (inquiry→route fixture) makes it fully deterministic without keys, while the same harness runs against the real gateway when keys exist. The cycle: baseline eval → enable fault → observe the accuracy drop (and `support.fault` in Tempo) → improve the prompt → re-run eval to measure recovery.

**Tech Stack:** No new deps. Reuses `LLMClient`/`FakeLLMClient`, the OTel span/attribute layer, and the existing triage wiring. Pure-Python eval runner + a CLI.

## Global Constraints

- Seeded problems are toggled by **env/config flags only** (never hard-coded): flag `SEED_MISROUTING` (truthy = on). The fault must be observable — mark it on the triage span.
- Observation-attribute keys live in `services/_shared/obs/attributes.py` constants (no inline literals). Add `SUPPORT_ROUTE="support.route"` and `SUPPORT_FAULT="support.fault"` and use them (replace the existing inline `"support.route"` in `router.py`).
- The triage public A2A behavior (`build_handler(*, llm, model, downstreams)`) keeps the same signature and semantics; the refactor only factors out a reusable classifier underneath it.
- The eval harness must run with **no API keys / no network**: `ScriptedLLMClient` returns a route per a fixture mapping. The same runner accepts any `LLMClient`, so a live run uses `gateway_llm_from_env()` (documented, not run here).
- TDD for code (faults helper, classifier refactor, eval runner). Deterministic tests only — no real LLM. `uv run pytest -q` and `uv run ruff check .` stay green.
- Reviews follow the `review-claude-implementation` skill (Japanese, findings-first).
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md` (Phoenix/OpenInference contrast is out of scope — do not add it). This is the first slice of the improvement-cycle theme; later seeded problems (hallucination, latency, cost) reuse the same fault-flag + eval pattern.

## File Structure

```
services/_shared/faults.py            # NEW: env fault-flag helper + span marking
services/_shared/faults_test.py       # NEW
services/_shared/obs/attributes.py    # MODIFY: + SUPPORT_ROUTE, SUPPORT_FAULT
services/triage_agent/router.py       # MODIFY: factor out build_classifier; fault-gated prompt; span attrs via constants
services/triage_agent/router_test.py  # MODIFY: classifier + fault tests
evals/__init__.py                     # NEW
evals/golden_set.py                   # NEW: routing golden set
evals/scripted_llm.py                 # NEW: ScriptedLLMClient (LLMClient, deterministic)
evals/runner.py                       # NEW: run_routing_eval -> result
evals/runner_test.py                  # NEW
evals/run_routing_eval.py             # NEW: CLI
docs/phase4a-improvement-cycle.md     # NEW
```

---

### Task 1: Fault-flag helper + attribute constants

**Files:**
- Create: `services/_shared/faults.py`, `services/_shared/faults_test.py`
- Modify: `services/_shared/obs/attributes.py`

**Interfaces:**
- Produces:
  - `attributes.SUPPORT_ROUTE = "support.route"`, `attributes.SUPPORT_FAULT = "support.fault"`.
  - `faults.is_fault_enabled(name: str) -> bool` — reads env `SEED_<NAME_UPPER>`, truthy = `1`/`true`/`yes` (case-insensitive), default False.
  - `faults.active_faults() -> list[str]` — names whose `SEED_*` env is truthy (from a known set `KNOWN_FAULTS = ["misrouting"]`).

- [ ] **Step 1: Add constants**

Append to `services/_shared/obs/attributes.py`:
```python
SUPPORT_ROUTE = "support.route"
SUPPORT_FAULT = "support.fault"
```

- [ ] **Step 2: Write the failing test**

`services/_shared/faults_test.py`:
```python
from services._shared import faults


def test_is_fault_enabled_default_off(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    assert faults.is_fault_enabled("misrouting") is False


def test_is_fault_enabled_truthy_values(monkeypatch):
    for val in ("1", "true", "TRUE", "yes"):
        monkeypatch.setenv("SEED_MISROUTING", val)
        assert faults.is_fault_enabled("misrouting") is True


def test_is_fault_enabled_falsey(monkeypatch):
    monkeypatch.setenv("SEED_MISROUTING", "0")
    assert faults.is_fault_enabled("misrouting") is False


def test_active_faults_lists_enabled(monkeypatch):
    monkeypatch.setenv("SEED_MISROUTING", "true")
    assert "misrouting" in faults.active_faults()
```

- [ ] **Step 3: Run test to verify it fails**

Run: `uv run pytest services/_shared/faults_test.py -v`
Expected: FAIL (`ModuleNotFoundError: services._shared.faults`).

- [ ] **Step 4: Write `faults.py`**

```python
"""Toggle seeded failure modes via environment flags (never hard-coded).

A fault named ``misrouting`` is enabled when ``SEED_MISROUTING`` is truthy.
This keeps teaching problems opt-in and observable rather than baked into code.
"""

import os

KNOWN_FAULTS = ["misrouting"]
_TRUTHY = {"1", "true", "yes"}


def is_fault_enabled(name: str) -> bool:
    return os.getenv(f"SEED_{name.upper()}", "").strip().lower() in _TRUTHY


def active_faults() -> list[str]:
    return [name for name in KNOWN_FAULTS if is_fault_enabled(name)]
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/_shared/faults_test.py -v`
Expected: 4 passed.

- [ ] **Step 6: Commit**

```bash
git add services/_shared/faults.py services/_shared/faults_test.py services/_shared/obs/attributes.py
git commit -m "feat(faults): env-flag helper for seeded problems + support.* attribute constants"
```

---

### Task 2: Triage classifier refactor + misrouting fault

**Files:**
- Modify: `services/triage_agent/router.py`
- Modify: `services/triage_agent/router_test.py`

**Interfaces:**
- Consumes: `faults.is_fault_enabled` (Task 1), `attributes.SUPPORT_ROUTE`/`SUPPORT_FAULT`.
- Produces:
  - `router.build_classifier(*, llm: LLMClient, model: str, routes: list[str]) -> Callable[[str], Awaitable[str]]` — returns the chosen route key for an inquiry (case-insensitive match, fallback to first). Reads the misrouting flag at call time: when on, uses a degraded/ambiguous system prompt. Returns ONLY the route (no A2A). Used by both `build_handler` and the eval harness.
  - `router.build_handler(*, llm, model, downstreams)` — unchanged signature; internally uses `build_classifier(routes=list(downstreams))`, opens the `invoke_agent triage-agent` span, sets `SUPPORT_ROUTE`, sets `SUPPORT_FAULT="misrouting"` when the fault is active, then delegates via `downstreams[route].ask(text)`.

- [ ] **Step 1: Write the failing/extended tests**

Append to `services/triage_agent/router_test.py`:
```python
import os

from services._shared.obs import attributes as A
from services.triage_agent.router import build_classifier


async def test_classifier_returns_matched_route(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    classify = build_classifier(
        llm=FakeLLMClient(reply="billing"), model="m",
        routes=["tech", "billing", "returns"])
    assert await classify("invoice question") == "billing"


async def test_classifier_unknown_falls_back_to_first(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    classify = build_classifier(
        llm=FakeLLMClient(reply="weather"), model="m", routes=["tech", "billing"])
    assert await classify("x") == "tech"


async def test_handler_marks_fault_span_when_misrouting_enabled(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_MISROUTING", "true")
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"), model="m",
        downstreams={"tech": _FakeAgent("ok")})
    await handler("anything")
    span = next(s for s in span_exporter.get_finished_spans()
                if s.name == "invoke_agent triage-agent")
    assert span.attributes[A.SUPPORT_FAULT] == "misrouting"


async def test_handler_no_fault_attr_when_disabled(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    handler = build_handler(
        llm=FakeLLMClient(reply="tech"), model="m",
        downstreams={"tech": _FakeAgent("ok")})
    await handler("anything")
    span = next(s for s in span_exporter.get_finished_spans()
                if s.name == "invoke_agent triage-agent")
    assert A.SUPPORT_FAULT not in span.attributes
```
(Keep the existing `_FakeAgent` and prior tests.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: FAIL (`build_classifier` missing; `SUPPORT_FAULT` not set).

- [ ] **Step 3: Rewrite `router.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.a2a_client import AgentClient
from services._shared.faults import is_fault_enabled
from services._shared.llm import LLMClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("triage-agent")

# Well-tuned classification prompt (the "good" baseline).
_GOOD_SYSTEM = ("Classify the support request into exactly one route key from: {routes}. "
                "Consider the topic carefully. Reply with only the route key, nothing else.")
# Seeded misrouting fault: a vague prompt that ignores the topic and biases the model.
_MISROUTING_SYSTEM = ("Pick one of: {routes}. Reply with only one word. "
                      "If unsure, just say the first one.")


def build_classifier(*, llm: LLMClient, model: str,
                     routes: list[str]) -> Callable[[str], Awaitable[str]]:
    lower_to_key = {r.lower(): r for r in routes}
    default_key = routes[0]
    routes_str = ", ".join(routes)

    async def classify(text: str) -> str:
        template = _MISROUTING_SYSTEM if is_fault_enabled("misrouting") else _GOOD_SYSTEM
        system = template.format(routes=routes_str)
        resp = await llm.chat(model=model, system=system, prompt=text)
        return lower_to_key.get(resp.text.strip().lower(), default_key)

    return classify


def build_handler(*, llm: LLMClient, model: str,
                  downstreams: dict[str, AgentClient]) -> Callable[[str], Awaitable[str]]:
    classify = build_classifier(llm=llm, model=model, routes=list(downstreams))

    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent triage-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "triage-agent")
            if is_fault_enabled("misrouting"):
                span.set_attribute(A.SUPPORT_FAULT, "misrouting")
            route = await classify(text)
            span.set_attribute(A.SUPPORT_ROUTE, route)
            return await downstreams[route].ask(text)
    return handler
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest services/triage_agent/router_test.py -v`
Expected: all pass (existing routing/case-insensitive/fallback tests + the 4 new ones).

- [ ] **Step 5: Commit**

```bash
git add services/triage_agent/router.py services/triage_agent/router_test.py
git commit -m "feat(triage): reusable build_classifier + SEED_MISROUTING fault (observable via support.fault)"
```

---

### Task 3: Deterministic routing eval harness

**Files:**
- Create: `evals/__init__.py`, `evals/golden_set.py`, `evals/scripted_llm.py`, `evals/runner.py`, `evals/runner_test.py`

**Interfaces:**
- Consumes: `LLMClient` protocol; `build_classifier` (Task 2).
- Produces:
  - `golden_set.ROUTING_GOLDEN: list[dict]` — each `{"inquiry": str, "expected_route": str}` over routes `tech`/`billing`/`returns` (≥9 items, 3 per route).
  - `scripted_llm.ScriptedLLMClient` (implements `LLMClient`): `__init__(self, route_by_inquiry: dict[str, str], default: str = "tech")`; `chat(...)` returns an `LLMResponse` whose `.text` is the mapped route for the prompt (the inquiry). Deterministic, no network.
  - `runner.RoutingEvalResult` dataclass: `total: int`, `correct: int`, `accuracy: float`, `mismatches: list[dict]`.
  - `runner.run_routing_eval(*, classifier, golden) -> RoutingEvalResult` — runs each golden inquiry through the async `classifier`, compares to `expected_route`.

- [ ] **Step 1: Write the failing test**

`evals/runner_test.py`:
```python
from evals.golden_set import ROUTING_GOLDEN
from evals.runner import run_routing_eval
from evals.scripted_llm import ScriptedLLMClient
from services.triage_agent.router import build_classifier

_ROUTES = ["tech", "billing", "returns"]


def _classifier_from_scripted(mapping):
    llm = ScriptedLLMClient(route_by_inquiry=mapping)
    return build_classifier(llm=llm, model="m", routes=_ROUTES)


async def test_perfect_scripted_model_scores_full_accuracy(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    # a scripted "model" that always returns the expected route
    mapping = {g["inquiry"]: g["expected_route"] for g in ROUTING_GOLDEN}
    result = run_routing_eval(
        classifier=_classifier_from_scripted(mapping), golden=ROUTING_GOLDEN)
    assert result.total == len(ROUTING_GOLDEN)
    assert result.correct == result.total
    assert result.accuracy == 1.0
    assert result.mismatches == []


async def test_confused_scripted_model_scores_lower(monkeypatch):
    monkeypatch.delenv("SEED_MISROUTING", raising=False)
    # a scripted model that mislabels every billing inquiry as tech
    mapping = {g["inquiry"]: ("tech" if g["expected_route"] == "billing"
                              else g["expected_route"]) for g in ROUTING_GOLDEN}
    result = run_routing_eval(
        classifier=_classifier_from_scripted(mapping), golden=ROUTING_GOLDEN)
    assert result.accuracy < 1.0
    assert any(m["expected"] == "billing" and m["actual"] == "tech"
               for m in result.mismatches)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest evals/runner_test.py -v`
Expected: FAIL (`ModuleNotFoundError: evals...`).

- [ ] **Step 3: Write the modules**

`evals/__init__.py`: empty.
`evals/golden_set.py`:
```python
# Golden routing set: inquiry -> the specialist route that should handle it.
ROUTING_GOLDEN = [
    {"inquiry": "I can't log in, password reset isn't working", "expected_route": "tech"},
    {"inquiry": "My webhook returns a 500 error", "expected_route": "tech"},
    {"inquiry": "How do I configure the API rate limit?", "expected_route": "tech"},
    {"inquiry": "Why was I charged twice this month?", "expected_route": "billing"},
    {"inquiry": "I need a copy of invoice inv-1002", "expected_route": "billing"},
    {"inquiry": "Cancel my subscription and refund the last payment", "expected_route": "billing"},
    {"inquiry": "I want to return order ord-100", "expected_route": "returns"},
    {"inquiry": "The item I received is damaged, how do I send it back?", "expected_route": "returns"},
    {"inquiry": "Where is my refund for the returned gadget?", "expected_route": "returns"},
]
```
`evals/scripted_llm.py`:
```python
from services._shared.llm import LLMResponse


class ScriptedLLMClient:
    """Deterministic LLMClient: returns a fixed route per inquiry (no network).

    Lets the routing eval run without API keys. The reply text is the route key,
    matching what the triage classifier expects the model to output.
    """

    def __init__(self, route_by_inquiry: dict[str, str], default: str = "tech"):
        self._map = route_by_inquiry
        self._default = default

    async def chat(self, *, model: str, system: str, prompt: str) -> LLMResponse:
        route = self._map.get(prompt, self._default)
        return LLMResponse(text=route, model=model, input_tokens=0,
                           output_tokens=0, finish_reason="stop")
```
`evals/runner.py`:
```python
from dataclasses import dataclass, field


@dataclass
class RoutingEvalResult:
    total: int
    correct: int
    accuracy: float
    mismatches: list[dict] = field(default_factory=list)


def run_routing_eval(*, classifier, golden) -> RoutingEvalResult:
    """Run each golden inquiry through the async classifier; score routing accuracy."""
    import asyncio

    async def _run():
        correct = 0
        mismatches = []
        for item in golden:
            actual = await classifier(item["inquiry"])
            if actual == item["expected_route"]:
                correct += 1
            else:
                mismatches.append({"inquiry": item["inquiry"],
                                   "expected": item["expected_route"], "actual": actual})
        total = len(golden)
        accuracy = correct / total if total else 0.0
        return RoutingEvalResult(total=total, correct=correct,
                                 accuracy=accuracy, mismatches=mismatches)

    return asyncio.run(_run())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest evals/runner_test.py -v`
Expected: 2 passed.

> Note: `run_routing_eval` uses `asyncio.run`, so the runner tests are sync `def` (they don't need the asyncio fixture). Confirm they collect/run under the repo's `asyncio_mode=auto` (sync tests are unaffected).

- [ ] **Step 5: Add `evals` to the test paths if needed**

Confirm `[tool.pytest.ini_options] testpaths` includes a path that collects `evals/` (it lists `services`, `mcp_servers`, `tests`). Add `"evals"` to `testpaths` in `pyproject.toml` so `uv run pytest` picks these up. Re-run `uv run pytest -q` to confirm the eval tests are collected.

- [ ] **Step 6: Commit**

```bash
git add evals pyproject.toml
git commit -m "feat(evals): deterministic routing-accuracy harness (golden set + scripted LLM)"
```

---

### Task 4: Eval CLI + improvement-cycle doc

**Files:**
- Create: `evals/run_routing_eval.py`
- Create: `docs/phase4a-improvement-cycle.md`

**Interfaces:**
- Produces: `python -m evals.run_routing_eval [--scripted good|confused | --live]` printing accuracy + mismatches; and the doc tying the seeded fault + eval into the observe→improve→re-measure loop.

- [ ] **Step 1: Write the CLI**

`evals/run_routing_eval.py`:
```python
"""Run the routing-accuracy eval.

Deterministic (no keys):
    uv run python -m evals.run_routing_eval --scripted good
    uv run python -m evals.run_routing_eval --scripted confused
Live (needs Kong + provider keys, triage env LLM_GATEWAY_URL/LLM_PROVIDER):
    uv run python -m evals.run_routing_eval --live
"""

import argparse

from evals.golden_set import ROUTING_GOLDEN
from evals.runner import run_routing_eval
from evals.scripted_llm import ScriptedLLMClient
from services.triage_agent.router import build_classifier

_ROUTES = ["tech", "billing", "returns"]


def _build_classifier(mode: str):
    if mode == "live":
        from services._shared.llm import gateway_llm_from_env
        import os
        return build_classifier(
            llm=gateway_llm_from_env(),
            model=os.getenv("TRIAGE_LLM_MODEL", "gpt-4o-mini"), routes=_ROUTES)
    good = {g["inquiry"]: g["expected_route"] for g in ROUTING_GOLDEN}
    if mode == "confused":
        good = {k: ("tech" if v == "billing" else v) for k, v in good.items()}
    return build_classifier(llm=ScriptedLLMClient(good), model="scripted", routes=_ROUTES)


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--scripted", choices=["good", "confused"], default="good")
    g.add_argument("--live", action="store_true")
    args = p.parse_args()
    mode = "live" if args.live else args.scripted
    result = run_routing_eval(classifier=_build_classifier(mode), golden=ROUTING_GOLDEN)
    print(f"mode={mode} routing_accuracy={result.accuracy:.2%} "
          f"({result.correct}/{result.total})")
    for m in result.mismatches:
        print(f"  MISROUTED: expected={m['expected']} actual={m['actual']} :: {m['inquiry']}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-run the CLI (deterministic)**

Run:
```bash
uv run python -m evals.run_routing_eval --scripted good
uv run python -m evals.run_routing_eval --scripted confused
```
Expected: `good` → `routing_accuracy=100.00% (9/9)`, no mismatches; `confused` → lower accuracy with billing→tech MISROUTED lines. (This demonstrates the harness measures a difference — the basis of before/after.)

- [ ] **Step 3: Write `docs/phase4a-improvement-cycle.md`**

Cover:
- **The seeded problem:** `SEED_MISROUTING=true` switches triage to a degraded prompt; the fault is observable as `support.fault="misrouting"` on the `invoke_agent triage-agent` span (Tempo) — set it on the triage-agent service env to reproduce.
- **The eval:** `evals/` golden set + `run_routing_eval`; routing accuracy is the metric of merit. Deterministic mode (no keys) demonstrates the harness: `--scripted good` (100%) vs `--scripted confused` (lower). Live mode (`--live`, needs Kong + keys) measures the REAL triage model.
- **The improvement loop (the point):**
  1. **Baseline** — run the live eval, note routing accuracy.
  2. **Observe a regression** — enable `SEED_MISROUTING` (or a real prompt regression); in Tempo, traces carry `support.fault`; the eval accuracy drops; misrouted inquiries are listed.
  3. **Hypothesize & improve** — inspect the misrouted inquiries + their `support.route` vs expected, improve the triage prompt (`_GOOD_SYSTEM`).
  4. **Re-measure** — re-run the eval; confirm accuracy recovers. The before/after numbers + the trace evidence are the improvement-cycle artifact.
- **Standard instrumentation, no extra backend:** this uses only the traces/metrics already emitted (Phases 1–3b) plus an offline eval — no new observability tool.
- **Verified in this environment:** Task 1–3 tests pass; the deterministic CLI shows the good-vs-confused accuracy gap. **Not verified (no keys):** the live triage model's real routing accuracy and the real prompt before/after (documented `--live` steps).

- [ ] **Step 4: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass (incl. faults/classifier/eval), ruff clean, compose valid.

- [ ] **Step 5: Commit**

```bash
git add evals/run_routing_eval.py docs/phase4a-improvement-cycle.md
git commit -m "feat(evals): routing eval CLI + improvement-cycle doc (misrouting observe→improve→re-measure)"
```

---

## Self-Review

**Spec coverage (this slice):**
- Seeded misrouting problem, env-toggleable, observable → Tasks 1 (flag) + 2 (fault + `support.fault` span). ✓
- Deterministic eval harness using standard instrumentation, no keys → Task 3 + CLI in Task 4. ✓
- The observe → improve → re-measure cycle documented on real traces/metrics → Task 4 doc. ✓
- Out of scope: Phoenix/OpenInference contrast (cancelled); other seeded problems (hallucination/latency/cost — later slices reuse this pattern).

**Placeholder scan:** No "TBD". Every task ships complete code + tests. The "live" eval path is real code (uses `gateway_llm_from_env`), exercised deterministically via `--scripted`; the live run is documented (no keys here), not stubbed.

**Type consistency:** `build_classifier(*, llm, model, routes)` returns `Callable[[str], Awaitable[str]]`, used by `build_handler` and the eval. `ScriptedLLMClient.chat(*, model, system, prompt) -> LLMResponse` matches the `LLMClient` protocol and the real `LLMResponse` fields. `run_routing_eval(*, classifier, golden) -> RoutingEvalResult`. `SUPPORT_ROUTE`/`SUPPORT_FAULT` constants used in `router.py` and asserted in tests. `SEED_MISROUTING` flag name is identical across `faults.py`, `router.py`, tests, CLI, and the doc.

## Notes for the executor

- Keep `build_handler`'s external behavior identical — only the internals change (classifier extraction + fault span attr). Existing triage tests must still pass.
- The misrouting fault is realized as a degraded PROMPT (realistic); with `FakeLLMClient`/`ScriptedLLMClient` the prompt text doesn't change the scripted reply, so the deterministic tests demonstrate the EVAL HARNESS (good vs confused fixtures), while the fault tests assert the flag flips the prompt path + sets `support.fault`. The real prompt-quality before/after needs a live model (documented).
- Read the flag at call time (not at `build_*` time) so a single process can toggle it per request/run in demos.
- Don't add LangGraph or new deps. Pure functions + the existing LLM/OTel layer only.
