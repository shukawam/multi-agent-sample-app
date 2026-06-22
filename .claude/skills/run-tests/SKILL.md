---
name: run-tests
description: Use when running this repo's test suite or lint — "run the tests", "run all tests", "is the suite green", checking before a commit, or after editing any service/MCP/shared code. Runs the full pytest suite plus ruff exactly the way this project expects (uv, asyncio, shared span_exporter fixture).
---

# Run tests + lint

This repo uses **uv**, **pytest** (with `pytest-asyncio`, `asyncio_mode=auto`), and **ruff**. Both must be green before declaring work done — a green lint gate is part of the done-criteria.

## Commands

Full suite + lint (the default — run both):
```bash
uv run pytest -q
uv run ruff check .
```

Focused run while iterating on one area:
```bash
uv run pytest services/<svc>/<file>_test.py -v
uv run pytest mcp_servers/<name>/server_test.py -v
```

Auto-fix lint (imports, formatting):
```bash
uv run ruff check --fix .
```

## What to expect

- Tests live next to the code as `*_test.py` (e.g. `services/billing_agent/graph_test.py`, `mcp_servers/orders_mcp/server_test.py`). `testpaths` covers `services`, `mcp_servers`, `tests`.
- Test count grows per phase (Phase 1 = 14, Phase 2a = 27). A passing run should report **N passed** with **0 warnings** — the a2a-sdk protobuf `DeprecationWarning`s are silenced by a scoped `filterwarnings` in `pyproject.toml`. New warnings appearing in output are a finding, not noise.
- Span assertions use the shared `span_exporter` fixture from the root `conftest.py` (one global TracerProvider, cleared per test). Tests must NOT create their own `TracerProvider` or touch private OpenTelemetry attributes — if you see that, it's a bug to fix (see git history of `conftest.py`).
- No network/API key is needed: LLM calls in tests use `FakeLLMClient`; MCP/A2A use in-process fakes or a locally-spawned server.

## Done means

`uv run pytest -q` → all passed, output pristine; `uv run ruff check .` → `All checks passed!`. If either fails, fix before claiming completion.
