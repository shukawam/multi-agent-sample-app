# Phase 4b: RAG Groundedness — Observe → Guard → Re-measure

This document walks through one complete observability-driven improvement cycle for the
tech-support agent: a seeded hallucination failure mode, how it appears in traces, the
engineering control that fixes it, and the eval that confirms the fix — using only the
instrumentation already in place from Phases 1–3b.

Cross-reference: **Phase 4a** (misrouting) follows the identical fault-flag + eval pattern
for a different failure mode (wrong specialist selected). This is the second application of
that pattern.

---

## 1. The seeded problem

`SEED_HALLUCINATION=true` is set in the `tech-support-agent` service environment
(see `compose.yaml`, `services/_shared/faults.py`, fault key `"hallucination"`).

With the fault active, the guard branch is skipped:

```python
if not hits:
    if not is_fault_enabled("hallucination"):
        return ABSTENTION_MESSAGE          # guard path: abstain, no LLM call
    span.set_attribute(A.SUPPORT_FAULT, "hallucination")  # fault path: fall through
```

When `kb-mcp` returns zero documents the agent calls the LLM anyway, producing an
answer with no retrieved context — a hallucination.

**Observable in Tempo / Langfuse:**  
Filter spans with `support.kb_hits=0` **and** `support.fault="hallucination"`.  
Every such span is a fabricated answer: the LLM was invoked without grounding context.

---

## 2. The guard (the improvement)

With the fault disabled (default), the guard kicks in the moment retrieval returns nothing:

```python
if not hits:
    if not is_fault_enabled("hallucination"):
        return ABSTENTION_MESSAGE  # no LLM call — no "chat" span emitted
```

Observable difference in traces:
- **Guard active:** the `invoke_agent tech-support-agent` span has `support.kb_hits=0`
  and **no** child `chat` span. The response is the fixed abstention string.
- **Fault active:** same parent span, but `support.fault="hallucination"` is set **and**
  a `chat <model>` child span is present, recording token usage.

The engineering control is a code-path check, not an LLM prompt. The trace makes it
auditable: zero KB hits with no chat span = well-behaved abstention; zero KB hits with a
chat span = hallucination risk.

---

## 3. The eval

`evals/run_groundedness_eval` (`python -m evals.run_groundedness_eval`) is the
deterministic, key-free harness.

**Metrics:**
- **Hallucination rate** — fraction of out-of-KB inquiries where the agent answered
  instead of abstaining. Target: 0%.
- **Coverage** — fraction of in-KB inquiries where the agent produced an answer.
  Target: 100% (the guard must not over-abstain when context exists).

**Important: what the eval measures**  
The eval injects KB hits per inquiry via `ScriptedKbToolClient` — a dict mapping each
inquiry string to its pre-set hit list. It does **not** run the `kb-mcp` retrieval service
and does **not** test substring or semantic matching of the retriever. What it measures is
the **groundedness guard**: given that retrieval returned N hits, does the handler abstain
(N=0, guard on) or answer (N>0, or N=0 with fault)?  
Real retriever quality (whether the kb-mcp server surfaces the right documents for a given
query) requires a live end-to-end run with Kong + keys + the kb-mcp container.

**Deterministic demo outputs:**

```
$ uv run python -m evals.run_groundedness_eval --grounded
mode=grounded hallucination_rate=0.00% (0/3 out-of-KB answered) coverage=100.00% (3/3 in-KB answered)

$ uv run python -m evals.run_groundedness_eval --hallucinating
mode=hallucinating hallucination_rate=100.00% (3/3 out-of-KB answered) coverage=100.00% (3/3 in-KB answered)
  HALLUCINATED (no KB context, answered anyway): Do you support on-premise air-gapped deployments?
  HALLUCINATED (no KB context, answered anyway): What is your company's carbon offset policy?
  HALLUCINATED (no KB context, answered anyway): Can I pay my subscription in cryptocurrency?
```

The gap between `--grounded` (0%) and `--hallucinating` (100%) is the measurable effect of
the guard. `FakeLLMClient` produces a fixed reply string, so no API key is needed; what
varies between modes is purely the code path taken.

---

## 4. The improvement loop

```
baseline eval (fault on)
    → hallucination_rate=100.00%, coverage=100.00%

observe in Tempo
    → filter spans: support.kb_hits=0 AND support.fault="hallucination"
    → confirm: LLM called for out-of-KB questions, answers fabricated

hypothesize
    → add groundedness guard: if hits==0 and fault off → return ABSTENTION_MESSAGE, no LLM call

implement
    → guard branch in graph.py (already present; toggle by disabling the fault env var)

re-measure
    → hallucination_rate=0.00%, coverage=100.00%
    → in Tempo: support.kb_hits=0 spans no longer have a "chat" child span
```

**Step-by-step:**

1. **Baseline (fault on):** Enable `SEED_HALLUCINATION=true`. Run the eval; observe
   `hallucination_rate=100.00%`. In Tempo, filter `support.kb_hits=0` to find spans where
   the LLM was called with empty context. Check `support.fault="hallucination"` confirms
   the fault path was taken.

2. **Identify the ungrounded answers:** The eval lists each hallucinated inquiry. In
   production, the same filter on Tempo surfaces real user questions where the agent
   fabricated an answer.

3. **Add the guard / disable the fault:** Remove `SEED_HALLUCINATION` from the service
   env (or set to `false`). The handler's guard branch is now active.

4. **Re-measure:** Run the eval again. `hallucination_rate=0.00%`, `coverage=100.00%`.
   In Tempo, spans with `support.kb_hits=0` now show no child `chat` span — the LLM was
   never called, confirming the guard fires.

---

## 5. Instrumentation

No new observability backend was added in Phase 4b. The full cycle uses:

- **Span attributes set in `graph.py`** (Phases 1–3b):
  - `gen_ai.agent.name` = `"tech-support-agent"` on every invocation span
  - `support.kb_hits` = number of documents returned by the KB tool
  - `support.fault` = `"hallucination"` when the fault path is taken
- **Child spans from `FakeLLMClient` / `AnthropicLLMClient`** (Phase 2–3a):
  - Presence/absence of a `chat <model>` span under the agent span distinguishes
    abstention from an LLM call
- **Tempo trace explorer** (Phase 3b): filter by attribute to find ungrounded spans
- **Offline eval** (`evals/`): deterministic, no keys, measures the guard in isolation

---

## 6. Verification status

**Verified in this environment (deterministic, no keys):**

- **44 tests pass** (`uv run pytest -q`), including groundedness graph tests
  (`evals/groundedness_runner_test.py`) and the routing eval tests.
- **CLI gap confirmed:** `--grounded` → 0% hallucination rate; `--hallucinating` → 100%.
  The gap is measurable and reproducible without a live LLM or retriever.

**Not verified (requires Kong + keys + running stack):**

- Real LLM-generated fabrications for out-of-KB questions (content quality, not just the
  abstain/answer binary).
- Real kb-mcp retrieval before/after the guard (whether the retriever itself returns
  relevant documents for in-KB questions).
- End-to-end trace in Tempo showing `support.kb_hits` and `support.fault` on a live
  request routed through `frontend-api → triage-agent → tech-support-agent → kb-mcp → Kong`.

A live run requires `docker compose up` with `ANTHROPIC_API_KEY` (or another provider key)
set in `.env`, then driving the stack with `bash scripts/send_inquiry.sh` and inspecting
the trace in Grafana/Tempo (see `docs/phase1-verification.md` for the Grafana/Tempo steps and
`docs/phase4a-improvement-cycle.md` for the sibling misrouting cycle).

---

## 7. Files

| Path | Role |
|---|---|
| `services/tech_support_agent/graph.py` | Groundedness guard + `ABSTENTION_MESSAGE` + `support.*` span attributes |
| `services/_shared/faults.py` | `is_fault_enabled("hallucination")` reads `SEED_HALLUCINATION` at call time |
| `services/_shared/obs/attributes.py` | `SUPPORT_KB_HITS`, `SUPPORT_FAULT` attribute name constants |
| `evals/golden_groundedness.py` | `GROUNDEDNESS_GOLDEN` — 3 in-KB / 3 out-of-KB golden items |
| `evals/scripted_kb.py` | `ScriptedKbToolClient` — injects per-inquiry KB hits, no network |
| `evals/groundedness_runner.py` | `run_groundedness_eval` — scores abstain vs answer, returns `GroundednessEvalResult` |
| `evals/run_groundedness_eval.py` | CLI entry point — `--grounded` / `--hallucinating` |
| `evals/groundedness_runner_test.py` | Pytest suite for graph + runner (guard on, guard bypassed, coverage) |
