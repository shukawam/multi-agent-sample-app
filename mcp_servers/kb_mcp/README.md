# kb-mcp Server

FastMCP streamable-http server exposing a `search_knowledge_base` tool.

## Running

```bash
uv run python -m mcp_servers.kb_mcp.server
```

The server starts on `http://127.0.0.1:8000` by default.

## Environment Variables

Override defaults with:

| Variable        | Default     | Description                      |
|-----------------|-------------|----------------------------------|
| `FASTMCP_HOST`  | `127.0.0.1` | Host/interface to bind on        |
| `FASTMCP_PORT`  | `8000`      | Port to listen on                |

MCP endpoint path: `/mcp`

Full URL: `http://127.0.0.1:8000/mcp`

## Smoke-run note

During development smoke-testing, the server starts cleanly on `http://127.0.0.1:8000`
and responds at `/mcp`. In environments where a Kong API gateway sits in front of
localhost (e.g., Kong Mesh / service mesh setups), direct curl to port 8000 may be
intercepted by Kong before reaching the server process. To bypass, curl directly
on the uvicorn socket or use `FASTMCP_HOST=0.0.0.0` with a non-intercepted port.

## Transport

Uses `streamable-http` transport so that OpenTelemetry trace context can be propagated
via HTTP headers (e.g., `traceparent`) to future Task 7 wiring.
