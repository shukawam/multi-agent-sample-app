---
name: new-agent
description: Use when adding a new specialist agent or a new MCP tool server to this repo — "add a <X> agent", "add an MCP server for <Y>", extending the support mesh, or wiring a new route into triage. Encodes the proven Phase 1/2a pattern so new components match the existing ones (A2A-served agent + FastMCP streamable-http tool server + OTel spans + compose wiring) instead of being reinvented.
---

# Add a new agent / MCP server

Follow the established pattern exactly — copy an existing component as the template. Always do it TDD (see the `run-tests` skill), and get attribute names from the `otel-genai-instrumentation` skill.

## Adding an MCP tool server

Template: `mcp_servers/billing_mcp/` (`data.py`, `server.py`, `server_test.py`).

1. `mcp_servers/<name>_mcp/{__init__.py, data.py, server.py, server_test.py}`.
2. `data.py`: a small in-memory dataset (or stateful list, like `ticket_mcp`).
3. `server.py`:
   - `mcp = FastMCP("<name>-mcp", json_response=True, stateless_http=True, port=int(os.environ.get("FASTMCP_PORT", <PORT>)))`
   - A **pure** function (e.g. `search_<x>(query)`) — this is what the unit test imports.
   - A `@mcp.tool()`-decorated wrapper whose **function name equals the tool name the agent will call** (FastMCP registers the tool under the decorated function's name). Keep it distinct from the pure function (pure `search_invoices` → tool `lookup_invoices`). The agent's `call_tool("lookup_invoices", ...)` must match this registered name.
   - `if __name__ == "__main__": mcp.run(transport="streamable-http")`
4. Test the **pure function** (no network).

## Adding a specialist agent

Template: `services/tech_support_agent/` (simple) or `services/returns_agent/` (with escalation).

1. `services/<name>_agent/{__init__.py, graph.py, app.py, main.py, graph_test.py}`.
2. `graph.build_handler(*, mcp, llm, model[, escalation]) -> Callable[[str], Awaitable[str]]`:
   - Wrap the whole handler in `with _tracer.start_as_current_span("invoke_agent <name>-agent") as span:` and set `span.set_attribute(A.GEN_AI_AGENT_NAME, "<name>-agent")` (constant from `services._shared.obs.attributes`).
   - Call the MCP tool, ground a prompt on the result, call `llm.chat(model=, system=, prompt=)`, return `resp.text`. The `chat`/`execute_tool` spans nest under the agent span automatically (context manager).
   - For escalation (like `returns_agent`): accept `escalation: AgentClient | None = None`; on a concrete condition (e.g. empty MCP result), `span.set_attribute("support.escalated", True)` and `return await escalation.ask(text)` **before** any LLM call.
3. `app.create_app()`: read `<X>_MCP_URL` (required, `os.environ[...]`) + optional URLs (`os.getenv` with defaults); wire `AnthropicLLMClient`; default to a valid current model id (`claude-sonnet-4-6` for specialists, `claude-haiku-4-5-20251001` for cheap roles); `build_agent_app(name=, description=, url=, handler=)`.
4. `main.py`: `init_telemetry("<name>-agent")` then `uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "<PORT>")))`.
5. Test with `FakeLLMClient`, a fake MCP (`call_tool` returns fixed data), a fake `AgentClient` for escalation, and the shared `span_exporter` fixture. Assert behavior + the `invoke_agent` span + agent-name attribute. NO new TracerProvider, NO private OTel attrs.

## Wire it in

- **Ports** (keep the convention): agents 9001–90xx, MCP servers 8000–80xx. Pick the next free one.
- **Triage routing**: to make a new specialist reachable, add it to `services/triage_agent/app.py`'s `downstreams` dict (lowercase key) and add `<KEY>_URL` to the triage env in `compose.yaml`.
- **compose.yaml**: add the service block using the shared YAML anchors (defined at the top of the file). Pattern:
  ```yaml
    <name>:
      container_name: <name>
      <<:
        - *common        # network: llm-o11y-network
        - *build         # build: context . / Dockerfile
      command: ["uv", "run", "python", "-m", "services.<name>_agent.main"]
      environment:
        <<: *otel-env    # OTEL_EXPORTER_OTLP_ENDPOINT
        <X>_MCP_URL: "http://<x>-mcp:80NN/mcp"
        <NAME>_URL: "http://<name>-agent:90NN"
        ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"   # agents only
      depends_on:
        - <x>-mcp
        - otel-collector
  ```
  MCP servers use the same shape but with `FASTMCP_HOST`/`FASTMCP_PORT` instead of the agent env. Always set `container_name`, merge `*common` (so it joins `llm-o11y-network`) and `*build`, and merge `*otel-env` into `environment`. Validate with `docker compose config`.

## Finish

Run the `run-tests` skill (suite + ruff green), then optionally the `run-stack` skill to see the new component in a live trace.
