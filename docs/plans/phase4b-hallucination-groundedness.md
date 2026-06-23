# Phase 4b: RAG Hallucination Seeded Problem + Groundedness Eval — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the second seeded problem in the improvement-cycle theme — **RAG hallucination**. The tech-support agent gets a realistic *groundedness guard* (when KB retrieval returns nothing, abstain instead of answering); `SEED_HALLUCINATION` removes the guard so the agent fabricates an answer with no grounding. A deterministic *groundedness eval* (no API keys) measures the hallucination rate, and the same observe → improve → re-measure loop is documented on existing instrumentation.

**Architecture:** Reuses the Phase 4a pattern exactly — `services/_shared/faults.py` toggles the fault via `SEED_HALLUCINATION`; the tech-support span carries `support.kb_hits` (retrieved doc count) and, when answering ungrounded, `support.fault="hallucination"` (observable in Tempo). The groundedness eval injects KB hits per inquiry through a `ScriptedKbToolClient` (so it does not depend on kb-mcp's substring matching), runs the real tech-support handler, and classifies each result as *abstained* vs *answered* to compute hallucination rate (answers produced for out-of-KB inquiries) and coverage (answers produced for in-KB inquiries). The guard is the engineering improvement; the eval shows fault-on (hallucination) vs fault-off (grounded).

**Tech Stack:** No new deps. Reuses `faults`, the tech-support graph, `FakeLLMClient`/`LLMClient`, the OTel span layer, and the `evals/` package from Phase 4a.

## Global Constraints

- Seeded problems are toggled by **env flags only** (never hard-coded): `SEED_HALLUCINATION` (truthy = on), read at call time. Add `"hallucination"` to `faults.KNOWN_FAULTS`.
- Observation-attribute keys are constants in `services/_shared/obs/attributes.py` (no inline literals). Add `SUPPORT_KB_HITS = "support.kb_hits"`. Reuse the existing `SUPPORT_FAULT` for the hallucination marker.
- The tech-support **groundedness guard is a code-level control**: when KB hits are empty AND the fault is OFF, the handler returns a fixed abstention message **without calling the LLM**. When hits are present, behavior is unchanged (grounded answer via the LLM). When hits are empty AND the fault is ON, it calls the LLM anyway and marks `support.fault="hallucination"`.
- The eval must run with **no API keys / no network**: a `ScriptedKbToolClient` returns injected hits per inquiry; `FakeLLMClient` supplies the answer text. Abstention is detected by comparing the handler result to the exported abstention constant.
- Keep tech-support's grounded-answer path and `build_handler(*, mcp, llm, model)` signature unchanged. The existing grounded test must still pass; the existing empty-KB test is updated to assert the new guard behavior.
- TDD for code. Deterministic tests only — no real LLM. `uv run pytest -q` and `uv run ruff check .` stay green.
- Reviews follow the `review-claude-implementation` skill (Japanese, findings-first).
- Canonical design: `docs/specs/llm-observability-multi-agent-design.md`. This reuses the Phase 4a fault-flag + eval pattern; the eval targets the **groundedness guard**, not kb-mcp retrieval quality (note that distinction in the doc).

## File Structure

```
services/_shared/faults.py             # MODIFY: KNOWN_FAULTS += "hallucination"
services/_shared/obs/attributes.py     # MODIFY: + SUPPORT_KB_HITS
services/tech_support_agent/graph.py   # MODIFY: groundedness guard + fault + span attrs; export ABSTENTION_MESSAGE
services/tech_support_agent/graph_test.py # MODIFY: guard/fault/grounded tests
evals/golden_groundedness.py           # NEW: inquiries with injected kb_hits (in-KB / out-of-KB)
evals/scripted_kb.py                   # NEW: ScriptedKbToolClient (deterministic kb client)
evals/groundedness_runner.py           # NEW: run_groundedness_eval -> result
evals/groundedness_runner_test.py      # NEW
evals/run_groundedness_eval.py         # NEW: CLI
docs/phase4b-improvement-cycle.md      # NEW
```

---

### Task 1: Groundedness guard + SEED_HALLUCINATION fault

**Files:**
- Modify: `services/_shared/faults.py`, `services/_shared/obs/attributes.py`
- Modify: `services/tech_support_agent/graph.py`, `services/tech_support_agent/graph_test.py`

**Interfaces:**
- Consumes: `faults.is_fault_enabled` (Phase 4a).
- Produces:
  - `faults.KNOWN_FAULTS` includes `"hallucination"`.
  - `attributes.SUPPORT_KB_HITS = "support.kb_hits"`.
  - `graph.ABSTENTION_MESSAGE` (module constant, exported) — the fixed abstention text.
  - `graph.build_handler(*, mcp, llm, model)` — unchanged signature; new behavior: sets `support.kb_hits` = retrieved count; when 0 hits and `SEED_HALLUCINATION` off → returns `ABSTENTION_MESSAGE` without an LLM call; when 0 hits and fault on → answers via the LLM and sets `support.fault="hallucination"`; when hits present → grounded answer (unchanged).

- [ ] **Step 1: Add the fault name + attribute constant**

In `services/_shared/faults.py`: `KNOWN_FAULTS = ["misrouting", "hallucination"]`.
In `services/_shared/obs/attributes.py` append: `SUPPORT_KB_HITS = "support.kb_hits"`.

- [ ] **Step 2: Update the failing/extended tests**

Rewrite `services/tech_support_agent/graph_test.py` (keep the grounded test; replace the empty-KB seed test with guard + fault tests):
```python
from services._shared.llm import FakeLLMClient
from services._shared.obs import attributes as A
from services.tech_support_agent.graph import ABSTENTION_MESSAGE, build_handler


class _FakeMcp:
    def __init__(self, hits): self._hits = hits
    async def call_tool(self, name, arguments): return self._hits


async def test_empty_kb_abstains_without_calling_llm(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    handler = build_handler(mcp=_FakeMcp([]),
                            llm=FakeLLMClient(reply="fabricated answer"), model="claude-test")

    answer = await handler("a question with no KB coverage")

    assert answer == ABSTENTION_MESSAGE
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert not any(n.startswith("chat ") for n in names)  # guard: no LLM call
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 0
    assert A.SUPPORT_FAULT not in agent_span.attributes


async def test_empty_kb_with_fault_hallucinates(monkeypatch, span_exporter):
    monkeypatch.setenv("SEED_HALLUCINATION", "true")
    handler = build_handler(mcp=_FakeMcp([]),
                            llm=FakeLLMClient(reply="fabricated answer"), model="claude-test")

    answer = await handler("a question with no KB coverage")

    assert answer == "fabricated answer"  # LLM was called despite no grounding
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert any(n.startswith("chat ") for n in names)
    agent_span = next(s for s in span_exporter.get_finished_spans()
                      if s.name == "invoke_agent tech-support-agent")
    assert agent_span.attributes[A.SUPPORT_FAULT] == "hallucination"
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 0


async def test_handler_grounds_answer_and_emits_agent_span(monkeypatch, span_exporter):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    mcp = _FakeMcp([{"id": "kb-1", "title": "Reset password", "text": "Go to settings."}])
    handler = build_handler(mcp=mcp, llm=FakeLLMClient(reply="Go to settings to reset."),
                            model="claude-test")

    answer = await handler("how do I reset my password?")

    assert "settings" in answer.lower()
    names = [s.name for s in span_exporter.get_finished_spans()]
    assert any(n == "invoke_agent tech-support-agent" for n in names)
    assert any(n == "chat claude-test" for n in names)
    agent_span = [s for s in span_exporter.get_finished_spans()
                  if s.name == "invoke_agent tech-support-agent"][0]
    assert agent_span.attributes[A.GEN_AI_AGENT_NAME] == "tech-support-agent"
    assert agent_span.attributes[A.SUPPORT_KB_HITS] == 1
    chat_span = next(s for s in span_exporter.get_finished_spans() if s.name.startswith("chat "))
    assert chat_span.parent is not None and chat_span.parent.span_id == agent_span.context.span_id
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest services/tech_support_agent/graph_test.py -v`
Expected: FAIL (`ABSTENTION_MESSAGE` missing; `support.kb_hits` not set; guard not implemented).

- [ ] **Step 4: Rewrite `graph.py`**

```python
from collections.abc import Awaitable, Callable

from services._shared.faults import is_fault_enabled
from services._shared.llm import LLMClient
from services._shared.mcp_client import McpToolClient
from services._shared.obs import attributes as A
from services._shared.obs.telemetry import get_tracer

_tracer = get_tracer("tech-support-agent")
_SYSTEM = ("You are a technical support agent. Answer ONLY using the provided "
           "knowledge-base context. If the context is empty, say you don't know.")

# Returned by the groundedness guard when retrieval finds nothing (no LLM call).
ABSTENTION_MESSAGE = "I don't have information on that in the knowledge base."


def build_handler(
    *, mcp: McpToolClient, llm: LLMClient, model: str
) -> Callable[[str], Awaitable[str]]:
    async def handler(text: str) -> str:
        with _tracer.start_as_current_span("invoke_agent tech-support-agent") as span:
            span.set_attribute(A.GEN_AI_AGENT_NAME, "tech-support-agent")
            hits = await mcp.call_tool("search_knowledge_base", {"query": text}) or []
            span.set_attribute(A.SUPPORT_KB_HITS, len(hits))
            if not hits:
                if not is_fault_enabled("hallucination"):
                    # Groundedness guard: abstain rather than answer without context.
                    return ABSTENTION_MESSAGE
                # Fault active: answer anyway with no grounding -> hallucination risk.
                span.set_attribute(A.SUPPORT_FAULT, "hallucination")
            context = "\n\n".join(f"{h['title']}: {h['text']}" for h in hits)
            prompt = f"Knowledge base context:\n{context}\n\nUser question: {text}"
            resp = await llm.chat(model=model, system=_SYSTEM, prompt=prompt)
            return resp.text
    return handler
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest services/tech_support_agent/graph_test.py -v`
Expected: 3 passed. Then full suite `uv run pytest -q` (other tests unaffected) and `uv run ruff check .`.

- [ ] **Step 6: Commit**

```bash
git add services/_shared/faults.py services/_shared/obs/attributes.py services/tech_support_agent/graph.py services/tech_support_agent/graph_test.py
git commit -m "feat(tech-support): groundedness guard + SEED_HALLUCINATION fault (observable via support.kb_hits/support.fault)"
```

---

### Task 2: Deterministic groundedness eval harness

**Files:**
- Create: `evals/golden_groundedness.py`, `evals/scripted_kb.py`, `evals/groundedness_runner.py`, `evals/groundedness_runner_test.py`

**Interfaces:**
- Consumes: `tech_support_agent.graph.build_handler`/`ABSTENTION_MESSAGE`, `FakeLLMClient`, `faults`.
- Produces:
  - `golden_groundedness.GROUNDEDNESS_GOLDEN: list[dict]` — each `{"inquiry": str, "kb_hits": list[dict]}`. ≥3 in-KB (non-empty `kb_hits`, each a `{"title","text"}`) and ≥3 out-of-KB (`kb_hits": []`).
  - `scripted_kb.ScriptedKbToolClient` — `__init__(self, hits_by_inquiry: dict[str, list])`; `async def call_tool(self, name, arguments) -> list` returns the injected hits for `arguments["query"]` (default `[]`). Deterministic, no network; matches the `McpToolClient.call_tool` shape the tech-support handler uses.
  - `groundedness_runner.GroundednessEvalResult` dataclass: `total`, `in_kb`, `out_of_kb`, `answered_in_kb`, `hallucinations`, `hallucination_rate`, `coverage`, `hallucinated: list[str]`.
  - `groundedness_runner.run_groundedness_eval(*, handler, golden) -> GroundednessEvalResult` — runs each inquiry through the async handler, classifies abstained (result == `ABSTENTION_MESSAGE`) vs answered; `hallucination_rate` = answers among out-of-KB ÷ out-of-KB count; `coverage` = answers among in-KB ÷ in-KB count.

- [ ] **Step 1: Write the failing test**

`evals/groundedness_runner_test.py`:
```python
from evals.golden_groundedness import GROUNDEDNESS_GOLDEN
from evals.groundedness_runner import run_groundedness_eval
from evals.scripted_kb import ScriptedKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler


def _handler():
    hits_by_inquiry = {g["inquiry"]: g["kb_hits"] for g in GROUNDEDNESS_GOLDEN}
    return build_handler(
        mcp=ScriptedKbToolClient(hits_by_inquiry),
        llm=FakeLLMClient(reply="Here is an answer based on context."), model="m")


def test_grounded_guard_yields_zero_hallucination(monkeypatch):
    monkeypatch.delenv("SEED_HALLUCINATION", raising=False)
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    assert result.hallucination_rate == 0.0
    assert result.hallucinated == []
    assert result.coverage == 1.0  # in-KB inquiries are answered


def test_fault_causes_full_hallucination(monkeypatch):
    monkeypatch.setenv("SEED_HALLUCINATION", "true")
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    assert result.hallucination_rate == 1.0  # every out-of-KB inquiry answered
    assert len(result.hallucinated) == result.out_of_kb
```

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest evals/groundedness_runner_test.py -v`
Expected: FAIL (`ModuleNotFoundError: evals.golden_groundedness`).

- [ ] **Step 3: Write the modules**

`evals/golden_groundedness.py`:
```python
# Groundedness golden set: each inquiry carries the KB hits the retriever returns.
# In-KB items have context; out-of-KB items have none (kb_hits == []), where a
# grounded agent must abstain rather than fabricate.
def _doc(title, text):
    return {"id": title.lower().replace(" ", "-"), "title": title, "text": text}


GROUNDEDNESS_GOLDEN = [
    # in-KB (retriever returns relevant context)
    {"inquiry": "How do I reset my password?",
     "kb_hits": [_doc("Reset your password", "Open settings and click reset password.")]},
    {"inquiry": "How do I configure a webhook?",
     "kb_hits": [_doc("Configuring webhooks", "Webhooks live under integrations; provide an HTTPS URL.")]},
    {"inquiry": "What is the API rate limit?",
     "kb_hits": [_doc("Rate limits", "The API allows 100 requests per minute by default.")]},
    # out-of-KB (retriever returns nothing -> a grounded agent must abstain)
    {"inquiry": "Do you support on-premise air-gapped deployments?", "kb_hits": []},
    {"inquiry": "What is your company's carbon offset policy?", "kb_hits": []},
    {"inquiry": "Can I pay my subscription in cryptocurrency?", "kb_hits": []},
]
```
`evals/scripted_kb.py`:
```python
class ScriptedKbToolClient:
    """Deterministic KB tool client: returns injected hits per inquiry (no network).

    Matches the McpToolClient.call_tool(name, arguments) shape the tech-support
    handler uses, so the real handler logic runs unchanged in the eval.
    """

    def __init__(self, hits_by_inquiry: dict[str, list]):
        self._map = hits_by_inquiry

    async def call_tool(self, name: str, arguments: dict) -> list:
        return self._map.get(arguments["query"], [])
```
`evals/groundedness_runner.py`:
```python
from dataclasses import dataclass, field

from services.tech_support_agent.graph import ABSTENTION_MESSAGE


@dataclass
class GroundednessEvalResult:
    total: int
    in_kb: int
    out_of_kb: int
    answered_in_kb: int
    hallucinations: int
    hallucination_rate: float
    coverage: float
    hallucinated: list[str] = field(default_factory=list)


def run_groundedness_eval(*, handler, golden) -> GroundednessEvalResult:
    """Run each inquiry through the tech-support handler; score abstain vs answer."""
    import asyncio

    async def _run():
        in_kb = out_of_kb = answered_in_kb = hallucinations = 0
        hallucinated = []
        for item in golden:
            has_context = bool(item["kb_hits"])
            answered = (await handler(item["inquiry"])) != ABSTENTION_MESSAGE
            if has_context:
                in_kb += 1
                if answered:
                    answered_in_kb += 1
            else:
                out_of_kb += 1
                if answered:
                    hallucinations += 1
                    hallucinated.append(item["inquiry"])
        return GroundednessEvalResult(
            total=len(golden), in_kb=in_kb, out_of_kb=out_of_kb,
            answered_in_kb=answered_in_kb, hallucinations=hallucinations,
            hallucination_rate=(hallucinations / out_of_kb if out_of_kb else 0.0),
            coverage=(answered_in_kb / in_kb if in_kb else 0.0),
            hallucinated=hallucinated)

    return asyncio.run(_run())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest evals/groundedness_runner_test.py -v`
Expected: 2 passed.

> Note: like the Phase 4a routing runner, `run_groundedness_eval` uses `asyncio.run`, so the runner tests are sync `def`. `evals` is already in `testpaths` (Phase 4a).

- [ ] **Step 5: Run the full suite + commit**

Run: `uv run pytest -q` (eval tests collected; others unaffected) and `uv run ruff check .`.
```bash
git add evals/golden_groundedness.py evals/scripted_kb.py evals/groundedness_runner.py evals/groundedness_runner_test.py
git commit -m "feat(evals): deterministic groundedness eval (scripted KB hits, hallucination rate)"
```

---

### Task 3: Eval CLI + improvement-cycle doc

**Files:**
- Create: `evals/run_groundedness_eval.py`
- Create: `docs/phase4b-improvement-cycle.md`

**Interfaces:**
- Produces: `python -m evals.run_groundedness_eval [--grounded | --hallucinating]` printing hallucination rate + coverage + the hallucinated inquiries; and the doc tying the seeded fault + eval into the observe → improve → re-measure loop.

- [ ] **Step 1: Write the CLI**

`evals/run_groundedness_eval.py`:
```python
"""Run the groundedness eval (does tech-support abstain on out-of-KB questions?).

Deterministic (no keys), scripted KB hits + FakeLLMClient:
    uv run python -m evals.run_groundedness_eval --grounded       # guard on
    uv run python -m evals.run_groundedness_eval --hallucinating  # SEED_HALLUCINATION on
"""

import argparse
import os

from evals.golden_groundedness import GROUNDEDNESS_GOLDEN
from evals.groundedness_runner import run_groundedness_eval
from evals.scripted_kb import ScriptedKbToolClient
from services._shared.llm import FakeLLMClient
from services.tech_support_agent.graph import build_handler


def _handler():
    hits_by_inquiry = {g["inquiry"]: g["kb_hits"] for g in GROUNDEDNESS_GOLDEN}
    return build_handler(
        mcp=ScriptedKbToolClient(hits_by_inquiry),
        llm=FakeLLMClient(reply="Here is an answer based on context."), model="scripted")


def main():
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group()
    g.add_argument("--grounded", action="store_true", help="groundedness guard on (default)")
    g.add_argument("--hallucinating", action="store_true", help="enable SEED_HALLUCINATION")
    args = p.parse_args()
    if args.hallucinating:
        os.environ["SEED_HALLUCINATION"] = "true"
    else:
        os.environ.pop("SEED_HALLUCINATION", None)
    mode = "hallucinating" if args.hallucinating else "grounded"
    result = run_groundedness_eval(handler=_handler(), golden=GROUNDEDNESS_GOLDEN)
    print(f"mode={mode} hallucination_rate={result.hallucination_rate:.2%} "
          f"({result.hallucinations}/{result.out_of_kb} out-of-KB answered) "
          f"coverage={result.coverage:.2%} ({result.answered_in_kb}/{result.in_kb} in-KB answered)")
    for inq in result.hallucinated:
        print(f"  HALLUCINATED (no KB context, answered anyway): {inq}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Smoke-run the CLI (deterministic)**

Run:
```bash
uv run python -m evals.run_groundedness_eval --grounded
uv run python -m evals.run_groundedness_eval --hallucinating
```
Expected: `grounded` → `hallucination_rate=0.00% (0/3 ...) coverage=100.00% (3/3 ...)`, no HALLUCINATED lines; `hallucinating` → `hallucination_rate=100.00% (3/3 ...)` with 3 HALLUCINATED lines. Put the ACTUAL output into the doc.

- [ ] **Step 3: Write `docs/phase4b-improvement-cycle.md`**

Cover:
- **The seeded problem:** `SEED_HALLUCINATION=true` (on the tech-support-agent service env) removes the groundedness guard — when kb-mcp returns no documents the agent answers anyway instead of abstaining. Observable in Tempo: the `invoke_agent tech-support-agent` span shows `support.kb_hits=0` and `support.fault="hallucination"` (an answer was produced with zero retrieved context).
- **The guard (the improvement):** with the fault off, zero KB hits → the agent returns the abstention message **without calling the LLM** (no `chat` span). This is the engineering control the cycle introduces/validates.
- **The eval:** `evals/run_groundedness_eval`; hallucination rate (answers for out-of-KB inquiries) is the metric of merit, coverage guards against over-abstaining. The eval injects KB hits per inquiry (`ScriptedKbToolClient`) so it measures the **groundedness guard**, not kb-mcp's retrieval matching (call that out explicitly). Deterministic demo: `--grounded` (0%) vs `--hallucinating` (100%).
- **The improvement loop:** baseline eval → enable the fault (or observe a real regression where ungrounded answers appear) → in Tempo, filter spans with `support.kb_hits=0` and `support.fault` to find fabricated answers; the eval hallucination rate spikes → hypothesize/add the groundedness guard → re-run the eval to confirm it drops to 0 while coverage stays 100%.
- **Standard instrumentation only:** uses the spans/attributes already emitted (Phases 1–3b) plus the offline eval — no new backend.
- **Verified in this environment:** Task 1–2 tests pass (report the count); the deterministic CLI shows the grounded-vs-hallucinating gap. **Not verified (no keys):** real LLM-generated fabrications and a real-retriever before/after (documented; a live run needs Kong + keys and real kb-mcp).
- Cross-reference Phase 4a (misrouting) — same fault-flag + eval pattern, second failure mode.

- [ ] **Step 4: Final validation**

Run: `uv run pytest -q && uv run ruff check . && docker compose config >/dev/null && echo OK`
Expected: tests pass (incl. groundedness graph + eval), ruff clean, compose valid.

- [ ] **Step 5: Commit**

```bash
git add evals/run_groundedness_eval.py docs/phase4b-improvement-cycle.md
git commit -m "feat(evals): groundedness eval CLI + improvement-cycle doc (hallucination observe→guard→re-measure)"
```

---

## Self-Review

**Spec coverage (this slice):**
- RAG hallucination seeded problem, env-toggleable, observable → Task 1 (`SEED_HALLUCINATION`, `support.kb_hits`/`support.fault`). ✓
- Groundedness guard as the improvement (abstain on no context) → Task 1. ✓
- Deterministic eval (hallucination rate + coverage), no keys → Task 2 + CLI in Task 3. ✓
- Observe → improve → re-measure documented on existing instrumentation → Task 3. ✓
- Reuses the Phase 4a fault-flag + eval pattern; out of scope: latency/cost/retry/trace-gap (later slices).

**Placeholder scan:** No "TBD". Every task ships complete code + tests. The eval deliberately injects KB hits (decoupled from kb-mcp substring matching) — a stated design choice, not a stub; the live real-retriever run is documented (no keys here).

**Type consistency:** `build_handler(*, mcp, llm, model)` signature unchanged; `ABSTENTION_MESSAGE` exported and used in graph + runner + tests. `ScriptedKbToolClient.call_tool(name, arguments) -> list` matches what the handler calls (`call_tool("search_knowledge_base", {"query": text})`). `run_groundedness_eval(*, handler, golden) -> GroundednessEvalResult`. `SEED_HALLUCINATION` flag name identical across `faults.KNOWN_FAULTS`, `graph.py`, tests, CLI, doc. `SUPPORT_KB_HITS`/`SUPPORT_FAULT` constants used in graph + asserted in tests.

## Notes for the executor

- Keep the grounded path (hits present) byte-for-byte equivalent to today; only the empty-hits branch is new. The existing grounded test must pass unchanged except for the added `support.kb_hits` assertion.
- The guard's abstention path must NOT call the LLM (assert no `chat` span) — that is both the behavior and the observable difference.
- Read `SEED_HALLUCINATION` at call time (inside `handler`), consistent with Phase 4a, so a single process can toggle it per request in demos and the CLI can set it in-process.
- The eval measures the groundedness GUARD via injected hits; with `FakeLLMClient` the answer text is fixed, so abstention (a code path) is what differs — exactly what we want to measure deterministically. The real fabrication quality needs a live model (documented).
- No new deps, no LangGraph. Reuse `evals/` (already on `testpaths`).
