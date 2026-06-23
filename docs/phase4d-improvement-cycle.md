# Phase 4d: Token Cost Bloat — Observe → Trim → Re-measure

This document describes the Phase 4d eval-driven improvement cycle: how to detect a
token-cost regression caused by a bloated agent prompt, using metrics and traces already
emitted by Phases 1–3b, and how to confirm a fix by re-running the eval.

Cross-reference: **Phase 4a** (misrouting), **Phase 4b** (hallucination), and **Phase 4c**
(MCP latency) apply the identical fault-flag + eval pattern for other failure modes. This is
the **cost/metrics slice** — the first cycle whose primary observable is token-count metrics
(not just a trace attribute or span duration).

---

## 1. The Seeded Problem

`SEED_COST_BLOAT=true` (set on the `tech-support-agent` service env) makes the agent stuff
the prompt with redundant boilerplate before each LLM call, inflating input tokens. An
optional `COST_BLOAT_REPEAT` env var controls how many times the boilerplate is repeated
(default `20`).

```yaml
# compose.yaml — tech-support-agent service env (to reproduce)
environment:
  SEED_COST_BLOAT: "true"
  COST_BLOAT_REPEAT: "20"   # optional; default is 20
```

Internally, `services/_shared/faults.py` provides `maybe_bloat_context(context: str) -> str`,
called inside `services/tech_support_agent/graph.py` on the grounded answer path:

```python
context = "\n\n".join(f"{h['title']}: {h['text']}" for h in hits)
context = maybe_bloat_context(context)   # no-op when fault is off; pads when on
if is_fault_enabled("cost_bloat"):
    span.set_attribute(A.SUPPORT_FAULT, "cost_bloat")
prompt = f"Knowledge base context:\n{context}\n\nUser question: {text}"
resp = await llm.chat(model=model, system=_SYSTEM, prompt=prompt)
```

Both the agent span marker and the inflated prompt are set at the same call site. The flag
is read at call time, so it can be toggled without restarting the process. The groundedness
guard (`if not hits`) runs before the bloat — an empty-hits response still abstains without
any LLM call; bloat is only relevant on the grounded path.

---

## 2. How It Is Observed (Metrics-First)

This cycle is the first one in Phases 4a–4d whose primary observable is **metrics** —
token counts and cost — rather than a trace attribute or span duration.

**Primary observables (metrics):**

- **`gen_ai.usage.input_tokens`** span attribute on each `chat <model>` span (Tempo /
  Langfuse): rises from ~26 tokens (lean) to ~587 tokens (20× bloat) per request with the
  default `COST_BLOAT_REPEAT=20`.
- **`gen_ai.client.token.usage` metric** (Prometheus / Grafana "GenAI Client Metrics"
  dashboard): the `input` dimension spikes when cost bloat is enabled. Track this over time
  to spot a gradual or sudden cost increase even before individual traces are inspected.
- **Kong `ai_llm_tokens_total` and `ai_llm_cost_total`** (Grafana "Kong AI Gateway"
  dashboard): Kong counts tokens and estimates cost for every proxied LLM request. Both
  counters rise in proportion to the bloat multiplier. See `docs/phase3b-verification.md`
  for the dashboard layout and the Prometheus queries used.

**Secondary observable (trace attribute):**

- **`support.fault="cost_bloat"`** is set on the `invoke_agent tech-support-agent` span
  whenever the fault is active. This makes affected requests searchable in Tempo by
  attribute filter.

**The contrast with Phase 4c (MCP latency):**

| | Phase 4c — MCP latency | Phase 4d — cost bloat |
|---|---|---|
| Fault location | MCP *server* (`kb_mcp/server.py`) | Agent *handler* (`tech_support_agent/graph.py`) |
| `support.fault` set? | No — symptom is unlabeled | **Yes** — `"cost_bloat"` on the agent span |
| Primary observable | Span duration (`execute_tool` child span) | Token count metrics (`gen_ai.usage.input_tokens`, Kong `ai_llm_tokens_total`) |
| Secondary | None | `support.fault` attribute filter in Tempo |

Phase 4c is an unlabeled symptom requiring duration analysis. Phase 4d is a labeled symptom
with a metrics-first signal, matching the agent-side fault pattern from Phase 4a/4b.

**Where to look in Grafana:**

1. **"GenAI Client Metrics" dashboard** → `gen_ai.client.token.usage` (input dimension):
   watch for a spike or sustained elevation in average token count per request.
2. **"Kong AI Gateway" dashboard** → `ai_llm_tokens_total` and `ai_llm_cost_total`: rising
   counters with no corresponding increase in traffic volume.
3. **Grafana → Explore → Tempo**: filter by `support.fault = "cost_bloat"` to find the
   affected tech-support-agent spans. Inspect the `gen_ai.usage.input_tokens` attribute on
   the `chat` child span to confirm the inflated token count per request.

See `docs/phase3b-verification.md` for the Prometheus/Grafana steps and dashboard panels
used to surface these metrics.

---

## 3. The Eval

`evals/run_cost_eval` is the deterministic, key-free token-budget harness.

**Metric of merit:** token-budget breaches — requests where the estimated input token count
exceeds the budget. Target: 0 breaches (all requests within budget).

**How it works:** the eval wires `RecordingTokenLLMClient` (no network; records estimated
input tokens from prompt length via `estimate_tokens()`) and `ScriptedKbToolClient` (one
hit per inquiry, no KB service) into the real `build_handler`. It runs each of the 3 in-KB
golden inquiries (`evals/cost_golden.py`) through the handler and counts how many exceed
the 200-token budget.

The `estimate_tokens` heuristic (roughly 4 chars per token) is explicit — it is designed
for deterministic CI coverage. The live system uses real provider token counts from the
LLM response (`LLMResponse.input_tokens` on each `chat` call). Both paths produce a breach
count; only the source of the token number differs.

**Deterministic demo outputs (actual, verified):**

```
# --lean: no prompt bloat
$ uv run python -m evals.run_cost_eval --lean
mode=lean token_budget=200 p95=26 max=26 breaches=0/3

# --bloated: SEED_COST_BLOAT=true (COST_BLOAT_REPEAT default 20)
$ uv run python -m evals.run_cost_eval --bloated
mode=bloated token_budget=200 p95=587 max=587 breaches=3/3
  OVER BUDGET: 587 tokens :: How do I reset my password?
  OVER BUDGET: 587 tokens :: How do I configure a webhook?
  OVER BUDGET: 587 tokens :: What is the API rate limit?
```

The lean-vs-bloated gap (0 breaches, max=26 → 3/3 breaches, max=587) demonstrates the
harness is sensitive to the prompt-stuffing seeded by `SEED_COST_BLOAT`. No API key or
running service is required.

---

## 4. The Improvement Loop

```
baseline eval (fault off)
    → breaches=0/3, max=26, p95=26 — within budget

enable cost bloat
    → set SEED_COST_BLOAT=true on tech-support-agent service

observe in Grafana
    → gen_ai.client.token.usage (input) spikes
    → Kong ai_llm_tokens_total and ai_llm_cost_total rise
    → in Tempo: support.fault="cost_bloat" on agent spans; gen_ai.usage.input_tokens elevated

re-run eval
    → breaches=3/3, max=587, p95=587 — all requests over budget

hypothesize and mitigate
    → the grounded-path prompt is padded with redundant boilerplate
    → fix: include only the retrieved KB hits; strip boilerplate appended by maybe_bloat_context
    → in production: trim the prompt to only the top-N relevant hits; remove static padding

re-measure
    → breaches=0/3, max returns to ~26 — within budget
    → in Grafana: gen_ai.client.token.usage and Kong ai_llm_tokens_total drop to baseline
```

**Step-by-step:**

1. **Establish a baseline:** run `uv run python -m evals.run_cost_eval --lean`. Confirm
   `breaches=0/3`, `max` well under 200 tokens.

2. **Observe the regression:** enable `SEED_COST_BLOAT=true` on the tech-support-agent
   service and send traffic via `bash scripts/send_inquiry.sh`. In Grafana:
   - "GenAI Client Metrics" → `gen_ai.client.token.usage` input dimension rises.
   - "Kong AI Gateway" → `ai_llm_tokens_total` and `ai_llm_cost_total` counters climb.
   - Tempo → filter `support.fault = "cost_bloat"` to confirm affected spans; inspect
     `gen_ai.usage.input_tokens` on the `chat` child span.
   Re-run the eval with `--bloated`: `breaches=3/3`.

3. **Hypothesize:** the token count spike is localized to the grounded answer path (only
   spans with `support.kb_hits > 0` are affected; the abstention path has no chat span).
   The prompt's context section is the variable-length part. The bloat adds ~2,300 chars of
   irrelevant boilerplate per call, confirmed by inspecting the prompt in Langfuse or via
   `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`.

4. **Mitigate:** trim the prompt — include only the most relevant KB hit(s) (top-N truncated
   to a character limit), and remove or shorten any static boilerplate appended to the
   context. The change lives in `services/tech_support_agent/graph.py`. Disable
   `SEED_COST_BLOAT` to restore the clean path for measurement.

5. **Re-measure:** run `uv run python -m evals.run_cost_eval --lean` again.
   `breaches=0/3` confirms the fix. In Grafana, the token metrics and Kong cost counters
   drop back to the pre-bloat baseline. The before/after breach count and the
   before/after metric values are the improvement-cycle artifact.

---

## 5. Standard Instrumentation Only

This cycle uses only what was built in Phases 1–3b — no new backend, attribute, or metric:

- **`gen_ai.usage.input_tokens`** span attribute on each `chat` span (OTel GenAI
  instrumentation, Phase 3a): already emitted; rises with prompt size.
- **`gen_ai.client.token.usage` metric** (OTel GenAI instrumentation, Phase 3a): already
  exported to Prometheus and surfaced in the "GenAI Client Metrics" Grafana dashboard.
- **Kong `ai_llm_tokens_total` / `ai_llm_cost_total`** (Kong AI Gateway metrics, Phase 2):
  already exported via the OTel Collector and surfaced in the "Kong AI Gateway" dashboard.
- **`support.fault="cost_bloat"`** span attribute (Phase 4d fault implementation, same
  pattern as 4a/4b): agent-side, searchable in Tempo.
- **Offline eval** (`evals/`): `run_cost_eval` + `RecordingTokenLLMClient` —
  deterministic, no keys, measures the token budget in isolation.
- No Phoenix, no Langfuse dataset API, no new sidecar.

---

## 6. Verification Status

**Verified in this environment (deterministic, no keys):**

- **60 tests pass** (`uv run pytest -q`), including the cost eval harness tests in
  `evals/cost_runner_test.py`.
- **CLI gap confirmed:**
  - `--lean` → `breaches=0/3`, `max=26`, `p95=26` — within budget.
  - `--bloated` → `breaches=3/3`, `max=587`, `p95=587` — all over budget; 3 OVER BUDGET
    lines name each inquiry and its token count.
  The gap is measurable and reproducible without a live provider or running service.

**Not verified (requires running stack + keys):**

- Real provider token counts (not the `estimate_tokens` heuristic) from Anthropic or OpenAI
  for each request.
- Real `ai_llm_cost_total` and `ai_llm_tokens_total` values in Grafana under live load.
- A real prompt-trim before/after in the live stack (token drop in Grafana GenAI + Kong
  dashboards after removing the bloat from the context).
- End-to-end trace in Tempo showing `support.fault="cost_bloat"` on a live request routed
  through `frontend-api → triage-agent → tech-support-agent → Kong`.

A live run requires `docker compose up` with `ANTHROPIC_API_KEY` (or another provider key)
set in `.env`, then driving the stack with `bash scripts/send_inquiry.sh` and inspecting
dashboards in Grafana (see `docs/phase3b-verification.md` for the metric dashboard layout
and `README.md` for running the full stack). See `docs/phase4a-improvement-cycle.md`,
`docs/phase4b-improvement-cycle.md`, and `docs/phase4c-improvement-cycle.md` for the
sibling misrouting, hallucination, and MCP-latency cycles.

---

## 7. Files

| Path | Role |
|---|---|
| `services/_shared/faults.py` | `maybe_bloat_context()` reads `SEED_COST_BLOAT` + `COST_BLOAT_REPEAT` at call time; `_env_int` for safe numeric parsing |
| `services/tech_support_agent/graph.py` | Grounded path: calls `maybe_bloat_context`, sets `support.fault="cost_bloat"` when fault is active |
| `evals/cost_golden.py` | `COST_GOLDEN` — 3 in-KB golden inquiries |
| `evals/scripted_kb.py` | `ScriptedKbToolClient` — injects per-inquiry KB hits, no network |
| `evals/token_llm.py` | `RecordingTokenLLMClient` — records estimated input tokens per call, no network |
| `evals/tokens.py` | `estimate_tokens` — ~4 chars/token heuristic for deterministic eval |
| `evals/cost_runner.py` | `run_cost_eval` — runs golden set, counts budget breaches, returns `CostEvalResult` |
| `evals/cost_runner_test.py` | Pytest suite for cost eval (within-budget lean + breach bloated cases) |
| `evals/run_cost_eval.py` | CLI entry point — `--lean` / `--bloated` |
