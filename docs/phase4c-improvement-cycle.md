# Phase 4c: MCP Latency — Observe → Mitigate → Re-measure

This document describes the Phase 4c eval-driven improvement cycle: how to detect an MCP-layer
latency regression using traces already emitted by Phases 1–3b, and how to confirm a fix by
re-running the eval.

Cross-reference: **Phase 4a** (misrouting) and **Phase 4b** (hallucination) apply the identical
fault-flag + eval pattern for agent-side faults. This is the **first MCP-layer fault** and the
**first observed purely via span duration** — no `support.fault` marker is present.

---

## 1. The Seeded Problem

`SEED_MCP_LATENCY=true` (set on the `kb-mcp` service env) makes the knowledge-base tool slow.
An optional `MCP_LATENCY_SECONDS` env var controls the injected delay (default `2.0`s).

```yaml
# compose.yaml — kb-mcp service env (to reproduce)
environment:
  SEED_MCP_LATENCY: "true"
  MCP_LATENCY_SECONDS: "2.0"   # optional; default is 2.0s
```

Internally, `mcp_servers/kb_mcp/server.py` awaits `maybe_inject_latency()` (from
`services/_shared/faults.py`) before returning search results:

```python
async def _kb_tool(query: str) -> list[dict]:
    await maybe_inject_latency()   # SEED_MCP_LATENCY → asyncio.sleep(MCP_LATENCY_SECONDS)
    return search_kb(query)
```

The flag is read at call time, so it can be toggled without restarting the process and the
in-process eval CLI can set it in the same runtime.

---

## 2. How It Is Observed (The Contrast)

**The key difference from Phase 4a/4b:** the slow dependency lives in the MCP *server*, not
the agent. The MCP server emits no agent-level span — it is an external service from the
perspective of the tech-support agent. As a result:

- **Agent-side faults (Phase 4a/4b):** the agent span carries `support.fault="misrouting"` or
  `support.fault="hallucination"` — a labeled, searchable signal.
- **MCP latency (Phase 4c):** there is **no** `support.fault` marker on the client span. The
  fault is *unlabeled*. It surfaces only as an **elevated `execute_tool search_knowledge_base`
  span duration** — the client-side MCP call span that wraps the network call.

This is a realistic unlabeled symptom: the trace shows *where* the time went (the KB tool call),
not *why* (a seeded delay, a slow data source, a network hop). Diagnosing it requires span
duration analysis, not attribute filtering.

**Where to look in Grafana / Tempo:**

1. Open Grafana → Explore → Tempo.
2. Sort or filter spans by duration; look for `execute_tool search_knowledge_base` spans with
   duration ≥ 2s.
3. Alternatively, inspect the end-to-end request trace. Since Phase 3b introduced the A2A
   `OpenTelemetryMiddleware`, a single live request is now **one connected trace**:
   `frontend-api → triage-agent → tech-support-agent → kb-mcp → Kong/LLM`. The slow
   `execute_tool` span is visible inside that connected trace — you can see exactly how much
   of the overall request latency is attributable to the KB tool call, without any special
   attribute lookup.
4. A `execute_tool search_knowledge_base` span with duration ≫ expected (e.g. 2s instead of
   ~10ms) is the signal. The parent `invoke_agent tech-support-agent` span will show a
   correspondingly elevated total duration.

See `docs/phase1-verification.md` for the Grafana/Tempo steps to query spans by service and
inspect attribute values.

---

## 3. The Eval

`evals/run_latency_eval` is the deterministic, key-free latency-budget harness.

**Metric of merit:** latency-budget breaches — requests where the end-to-end handler time
exceeds `budget_s`. Target: 0 breaches (all requests within budget).

**How it works:** the eval injects the same `maybe_inject_latency()` delay in-process via
`LatentKbToolClient` (wraps the real `_kb_tool`, no network). It times the tech-support handler
for each of the 3 in-KB golden inquiries (`evals/latency_golden.py`) and counts breaches. Small
delays (0.2s demo, 0.1s budget) keep the suite fast; the live default is 2.0s.

**Deterministic demo outputs (actual, verified):**

```
# --fast: no injected latency
$ uv run python -m evals.run_latency_eval --fast
mode=fast budget=0.100s p95=0.000s max=0.000s breaches=0/3

# --slow: SEED_MCP_LATENCY=true, MCP_LATENCY_SECONDS=0.2
$ uv run python -m evals.run_latency_eval --slow
mode=slow budget=0.100s p95=0.201s max=0.201s breaches=3/3
  SLOW (> budget): 0.201s :: How do I reset my password?
  SLOW (> budget): 0.2s :: How do I configure a webhook?
  SLOW (> budget): 0.201s :: What is the API rate limit?
```

The fast-vs-slow gap (0 breaches → 3/3 breaches; p95 near 0 → 0.201s) demonstrates the
harness is sensitive to the MCP latency spike. `FakeLLMClient` produces a fixed reply string,
so no API key or running service is needed.

---

## 4. The Improvement Loop

```
baseline eval (no fault)
    → breaches=0/3, p95 near 0s — within budget

enable the latency spike
    → set SEED_MCP_LATENCY=true on kb-mcp service

observe in Tempo
    → execute_tool search_knowledge_base spans show duration ~2s
    → end-to-end request latency elevated (visible in the connected frontend→...→kb-mcp trace)
    → no support.fault attribute — symptom is unlabeled; must diagnose via duration

re-run eval
    → breaches=3/3, p95/max ≥ 2s — budget exceeded

hypothesize and mitigate (examples)
    → add a client-side timeout/retry budget in McpToolClient (fail fast on slow KB calls)
    → add a caching layer in front of the KB tool for frequent queries
    → remove or replace the slow dependency (e.g. switch to a faster retrieval backend)

re-measure
    → breaches return to 0/3, p95/max within budget
    → in Tempo: execute_tool spans back to ~10ms
```

**Step-by-step:**

1. **Establish a baseline:** run `uv run python -m evals.run_latency_eval --fast` (or `--slow`
   with fault disabled). Confirm `breaches=0/3`.

2. **Observe the regression:** enable `SEED_MCP_LATENCY=true` on the kb-mcp service and send
   traffic via `bash scripts/send_inquiry.sh`. In Tempo, sort `execute_tool search_knowledge_base`
   spans by duration — the 2s spans appear. Re-run the eval with `--slow`: `breaches=3/3`.

3. **Hypothesize:** the slow span points to the KB tool call. Check whether this is a
   retrieval-backend issue, a missing cache, or network overhead. The trace duration hierarchy
   (parent span time vs. child span time) localises the bottleneck.

4. **Mitigate:** implement one of the mitigation options (timeout, cache, dependency swap). The
   change lives in `McpToolClient` or the kb-mcp service — no new instrumentation needed.

5. **Re-measure:** run the eval again. `breaches=0/3` confirms the fix. In Tempo, the
   `execute_tool` span duration drops back to the expected range. The before/after breach count
   and the before/after span durations are the improvement-cycle artifact.

---

## 5. Standard Instrumentation Only

This cycle uses only what was built in Phases 1–3b — no new backend or attribute:

- **`execute_tool search_knowledge_base` span** (MCP client instrumentation, Phase 3b): span
  duration is the primary observable. The client emits this span; the server does not need to
  be instrumented separately.
- **Connected end-to-end trace** (A2A `OpenTelemetryMiddleware`, Phase 3b): the slow tool span
  is visible in the full frontend→triage→tech-support→kb-mcp trace without any additional
  wiring.
- **Offline eval** (`evals/`): `run_latency_eval` + `LatentKbToolClient` — deterministic, no
  keys, measures the latency budget in isolation.
- No Phoenix, no Langfuse dataset API, no new sidecar, no new span attribute.

---

## 6. Verification Status

**Verified in this environment (deterministic, no keys):**

- **53 tests pass** (`uv run pytest -q`), including the latency eval harness tests in
  `evals/latency_runner_test.py`.
- **CLI gap confirmed:** `--fast` → `breaches=0/3`, p95 ≈ 0s; `--slow` → `breaches=3/3`,
  p95 ≈ 0.201s. The gap is measurable and reproducible without a live service.

**Not verified (requires running stack + keys):**

- Real `execute_tool search_knowledge_base` span durations in Tempo under the live 2.0s
  default latency.
- Real end-to-end trace showing the slow KB span inside the connected frontend→…→escalation
  trace.
- Real mitigation (e.g. McpToolClient timeout) measured before/after in the live stack.

A live run requires `docker compose up` with `ANTHROPIC_API_KEY` (or another provider key) set
in `.env`, then driving the stack with `bash scripts/send_inquiry.sh` and inspecting traces in
Grafana/Tempo (see `docs/phase1-verification.md` for the Grafana/Tempo steps). See
`docs/phase4a-improvement-cycle.md` and `docs/phase4b-improvement-cycle.md` for the sibling
misrouting and hallucination cycles.

---

## 7. Files

| Path | Role |
|---|---|
| `services/_shared/faults.py` | `maybe_inject_latency()` reads `SEED_MCP_LATENCY` + `MCP_LATENCY_SECONDS` at call time |
| `mcp_servers/kb_mcp/server.py` | `_kb_tool` awaits the injected latency before returning results |
| `evals/latency_golden.py` | `LATENCY_GOLDEN` — 3 in-KB golden inquiries |
| `evals/latent_kb.py` | `LatentKbToolClient` — in-process KB client that runs the real `_kb_tool` (with latency) |
| `evals/latency_runner.py` | `run_latency_eval` — times the handler, counts budget breaches, returns `LatencyEvalResult` |
| `evals/latency_runner_test.py` | Pytest suite for latency eval (within-budget + breach cases) |
| `evals/run_latency_eval.py` | CLI entry point — `--fast` / `--slow` |
