---
name: run-stack
description: Use when starting/running this project's app or stack — "run the app", "start the stack", "bring it up", "send a test inquiry", "check the trace in Grafana", or confirming a change works end-to-end. Brings up the full multi-agent + observability stack via docker compose, drives it, and points at Grafana/Tempo. (This is the project-specific launch procedure the built-in `run` skill should defer to.)
---

# Run the stack

The whole system runs via Docker Compose. `compose.yaml` is at the repo root, so `docker compose` auto-detects it and auto-loads `./.env`.

## Prerequisite: API key

Agents call the LLM through `AnthropicLLMClient` (Phase ≤2a; Kong gateway later). The full inquiry chain needs a real key:
```bash
cp .env.example .env       # then edit: ANTHROPIC_API_KEY=sk-ant-...
```
Without a key you can still validate the **telemetry backbone** (collector → Tempo) — see "No-key mode" below.

## Bring it up

```bash
docker compose up --build -d
docker compose ps          # all services should be Up
```

Services & host ports: `frontend-api` :9000 (entrypoint), Grafana :3000, Tempo API :3200, OTel collector OTLP :4318. The agents (triage :9001, tech-support :9002, billing :9003, returns :9004, escalation :9005) and MCP servers (kb :8000, billing :8001, orders :8002, ticket :8003) talk over the compose network and are not all host-published.

> Heads-up: a separate Kong instance may already be running on this host (seen intercepting :8000). Our compose only publishes 3000/3200/4318/9000, so it shouldn't collide — but if a publish fails, check for the other Kong first.

## Drive it

```bash
bash scripts/send_inquiry.sh        # POST /inquiries on :9000
```
Try inputs that exercise each route: a tech question, a billing question (`acct-001`), a returns question for a known order (`ord-100`), and a returns question for an **unknown** order (triggers the returns→escalation A2A hop).

## See the trace

Open http://localhost:3000 → Explore → **Tempo** → Search (last 5 min) → open the trace rooted at `POST /inquiries`. Confirm the spans connect across services into one trace (frontend → triage → specialist → MCP `execute_tool` → `chat`), with `gen_ai.*` on LLM spans and `mcp.method.name` on tool spans. The deepest path (unknown order) reaches `…→ invoke_agent returns-agent → invoke_agent escalation-agent → execute_tool create_ticket`. Details in `docs/phase1-verification.md` / `docs/phase2a-verification.md`.

## No-key mode (telemetry backbone only)

```bash
docker compose up -d otel-collector lgtm
```
Then emit any OTLP span to `localhost:4318` and query Tempo inside the container:
`docker compose exec lgtm curl -s 'http://localhost:3200/api/search?tags=service.name%3D<svc>'`.

## Tear down

```bash
docker compose down -v
```
