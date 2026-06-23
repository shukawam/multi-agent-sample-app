# Phase 4a: Misrouting Observe → Improve → Re-measure Cycle

This document describes the Phase 4a eval-driven improvement cycle: how to detect a triage misrouting regression using traces already emitted by Phases 1–3b, and how to confirm a fix by re-running the eval.

## The Seeded Problem

`SEED_MISROUTING=true` (set on the `triage-agent` service env) switches the triage classifier to a degraded system prompt:

```
# Good baseline (_GOOD_SYSTEM in services/triage_agent/router.py)
"Classify the support request into exactly one route key from: {routes}. "
"Consider the topic carefully. Reply with only the route key, nothing else."

# Seeded degraded prompt (_MISROUTING_SYSTEM)
"Pick one of: {routes}. Reply with only one word. If unsure, just say the first one."
```

The vague prompt omits topic guidance and introduces a bias toward the first route (`tech`), causing billing inquiries to be misclassified as tech.

The fault is observable in existing traces without any new instrumentation: the `invoke_agent triage-agent` span carries `support.fault="misrouting"` whenever the flag is active. In Grafana Tempo, filter by `support.fault = "misrouting"` to find affected traces and inspect the `support.route` attribute to see which route was chosen versus what the customer described.

To reproduce: set `SEED_MISROUTING=true` in the `triage-agent` environment (compose.yaml or `.env`) and send billing inquiries through the system.

## The Eval

The `evals/` harness measures routing accuracy offline — no live traffic needed for the deterministic modes.

**Golden set** (`evals/golden_set.py`): 9 labeled inquiries, 3 per route (tech/billing/returns). Each item specifies `inquiry` and `expected_route`.

**Runner** (`evals/runner.py`): `run_routing_eval(*, classifier, golden) -> RoutingEvalResult` runs each inquiry through the classifier asynchronously and returns `total`, `correct`, `accuracy`, and `mismatches` (a list of `{inquiry, expected, actual}` dicts).

**CLI** (`evals/run_routing_eval.py`): wraps the runner with three modes.

```
# Deterministic (no keys required)
uv run python -m evals.run_routing_eval --scripted good
uv run python -m evals.run_routing_eval --scripted confused

# Live (needs Kong + provider keys; LLM_GATEWAY_URL + LLM_PROVIDER, optional TRIAGE_LLM_MODEL [default gpt-4o-mini])
uv run python -m evals.run_routing_eval --live
```

**Metric of merit:** routing accuracy = correct / total. A regression from the baseline (≥ 90% expected) to a degraded state (below threshold) flags a problem. The mismatches list names the specific inquiries that were misclassified — these become the starting point for prompt diagnosis.

## Verified in This Environment

Tests pass (41 passed), including routing eval harness tests in `evals/runner_test.py`.

The deterministic CLI confirms the harness measures a difference:

```
# --scripted good: scripted LLM always returns the correct route
$ uv run python -m evals.run_routing_eval --scripted good
mode=good routing_accuracy=100.00% (9/9)

# --scripted confused: scripted LLM mislabels billing→tech
$ uv run python -m evals.run_routing_eval --scripted confused
mode=confused routing_accuracy=66.67% (6/9)
  MISROUTED: expected=billing actual=tech :: Why was I charged twice this month?
  MISROUTED: expected=billing actual=tech :: I need a copy of invoice inv-1002
  MISROUTED: expected=billing actual=tech :: Cancel my subscription and refund the last payment
```

This good-vs-confused gap (100% → 66.67%) demonstrates the harness is sensitive to the class of misrouting seeded by `SEED_MISROUTING`. The scripted fixtures stand in for the real model in CI; the same accuracy metric applies to `--live`.

## Not Verified (No Keys)

The following steps require a running Kong AI Gateway with provider keys (`LLM_GATEWAY_URL`, `LLM_PROVIDER`, `OPENAI_API_KEY` or `ANTHROPIC_API_KEY`):

- Real baseline routing accuracy of the live triage model (`--live` without fault)
- Accuracy drop when `SEED_MISROUTING=true` is applied to the live model
- Actual prompt text effectiveness before/after prompt improvement

## The Improvement Loop

This loop ties together the traces already emitted (Phases 1–3b) and the offline eval — no new backend or observability tool is needed.

### Step 1: Establish a Baseline

Run the live eval on a healthy system:

```bash
uv run python -m evals.run_routing_eval --live
# Expected: mode=live routing_accuracy=≥90.00% (≥8/9)
```

Record the baseline accuracy as the reference for regression detection.

### Step 2: Observe a Regression

Enable the seeded fault:

```yaml
# compose.yaml — triage-agent service env
environment:
  SEED_MISROUTING: "true"
```

Then:

1. Send a batch of representative inquiries through the system (e.g., `scripts/send_inquiry.sh`).
2. In Grafana Tempo, query `support.fault = "misrouting"` — affected traces appear.
3. Inspect `support.route` on the `invoke_agent triage-agent` span in those traces to see actual vs. expected route.
4. Re-run the live eval:

```bash
uv run python -m evals.run_routing_eval --live
# Accuracy drops; MISROUTED lines identify the misclassified inquiries.
```

The `support.fault` trace attribute and the eval accuracy drop are two independent signals confirming the same regression. The mismatches list names which inquiry classes fail.

### Step 3: Hypothesize and Improve

From the MISROUTED lines and the trace evidence:

1. Identify the pattern: billing inquiries are being routed to `tech` because the degraded prompt lacks topic guidance.
2. Inspect `_GOOD_SYSTEM` vs `_MISROUTING_SYSTEM` in `services/triage_agent/router.py` to confirm the prompt difference.
3. Improve `_GOOD_SYSTEM` if the real baseline prompt is insufficient (add examples, clarify route boundaries, etc.).
4. Disable `SEED_MISROUTING` to restore the prompt path for the next measurement.

The live trace's captured system prompt (`gen_ai.input.messages` if `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`) can be compared before/after to validate the change is wired correctly.

### Step 4: Re-measure

```bash
uv run python -m evals.run_routing_eval --live
# Accuracy recovers to baseline (≥90%)
```

The before/after accuracy numbers plus the trace evidence (`support.fault` gone, `support.route` back to correct values) constitute the improvement-cycle artifact: observable regression → root cause from traces + eval → prompt fix → measurable recovery.

## Standard Instrumentation, No Extra Backend

This entire cycle uses only what was built in Phases 1–3b:

- **Traces** (Tempo via OTel Collector): `support.fault`, `support.route`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.input.messages` (opt-in).
- **Metrics** (Prometheus): `gen_ai.client.token.usage`, `gen_ai.client.operation.duration` — visible in Grafana dashboards.
- **Offline eval** (`evals/`): deterministic golden-set harness, no live model needed for CI.

No Phoenix, no Langfuse dataset API, no new sidecar. The improvement cycle is grounded in the same signals already exported to the LGTM stack.
