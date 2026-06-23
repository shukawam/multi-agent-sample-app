# Claude Code 実装レビュー観点

この文書は、Claude Code が主に実装した変更を Codex がレビューするための事前チェックリストです。レビューでは「仕様との差分」「既存パターンからの逸脱」「観測教材としての価値低下」を優先して確認します。

## レビューの基本姿勢

- 指摘は findings-first で、重大度順にファイル・行番号つきで書く。
- 仕様判断は `docs/specs/llm-observability-multi-agent-design.md`、実装上の作法は `CLAUDE.md` と `.claude/skills/` を基準にする。
- 変更外の既存課題は、今回の差分で悪化した場合だけ指摘する。
- 応対・レビューコメントは日本語で書く。コード、コマンド、ログ、属性名は原文を保つ。

## アーキテクチャ契約

- 経路は `frontend-api -> triage-agent -> specialist-agent -> MCP`、必要時のみ `returns-agent -> escalation-agent -> ticket-mcp`。
- 各サービスは独立起動可能で、`main.py` が `init_telemetry(<service-name>)` 後に `uvicorn.run(create_app(), ...)` する。
- A2A/MCP/LLM/telemetry の共通処理は `services/_shared/` に寄せ、各 agent の `app.py` と `graph.py` は薄く保つ。
- Phase 2a 時点では Kong、Langfuse、Phoenix、evals、status-mcp、仕込み問題スイッチは未実装または将来フェーズ扱い。追加時は docs と compose の整合を必ず見る。

## A2A レビュー

- `build_agent_app(*, name, description, url, handler)` と `AgentClient.ask(text)` の公開契約を壊していないか。
- Agent Card と JSON-RPC endpoint が A2A SDK の現行 shape に合っているか。
- テストでは `httpx.ASGITransport` と注入済み `httpx.AsyncClient` を使い、外部ネットワークに依存しないか。
- 二次委譲では trace context が切れないよう、`AgentClient` 経由で HTTPX 自動計装を通るか。

## MCP レビュー

- MCP サーバーは `FastMCP(..., json_response=True, stateless_http=True, port=int(os.environ.get("FASTMCP_PORT", <port>)))` を使う。
- `mcp.run(transport="streamable-http")` を維持する。stdio 化は trace context 伝播の教材価値を下げる。
- 純粋関数と `@mcp.tool()` wrapper を分け、agent 側 `call_tool("<tool-name>", ...)` と wrapper 関数名が一致しているか。
- MCP データ操作はテストで state reset できるか。`ticket_mcp` のような可変 state は `data.TICKETS.clear()` 相当を確認する。

## LLM とプロンプトレビュー

- LLM は `LLMClient` protocol 経由で注入し、テストでは `FakeLLMClient` を使う。
- specialist は取得した MCP 結果だけを根拠にする system prompt を保つ。
- `returns-agent` の order 未発見時は escalation に直行し、余計な LLM 呼び出しをしない。
- モデル ID や provider 変更は compose/docs/tests と整合し、依存や外部 API キーをテストに要求しない。

## OpenTelemetry レビュー

- 属性キーは `services/_shared/obs/attributes.py` の定数を使う。`gen_ai.system` は使わず、`gen_ai.provider.name` を使う。
- agent span は `invoke_agent <name>`、LLM span は `chat <model>`、MCP span は `execute_tool <tool>` の既存命名を維持する。
- `capture_content_enabled()` は既定 OFF。`gen_ai.input.messages` / `gen_ai.output.messages` は opt-in 時だけ出す。
- テストで新しい `TracerProvider` を作らない。root `conftest.py` の共有 `span_exporter` fixture を使う。
- span 名だけでなく、必要に応じて親子関係・属性・負の分岐も検証する。

## Compose / インフラレビュー

- `compose.yaml` は `x-common`、`x-build`、`x-otel-env` の anchors を使い、全サービスに `container_name` と `llm-o11y-network` を設定する。
- host publish は原則 `frontend-api:9000`、Grafana `3000`、Tempo API `3200`、OTel collector `4318` に限定する。
- agent には `ANTHROPIC_API_KEY: "${ANTHROPIC_API_KEY}"`、必要な内部 URL、`OTEL_EXPORTER_OTLP_ENDPOINT` を渡す。
- Docker イメージと Python 依存は version/tag を固定する。`:latest` は不可。
- collector の `otlphttp` alias 警告は既知の軽微課題。触る変更では `otlp_http` への移行可否を確認する。

## テストと検証

- 通常レビューで最低限見るコマンド: `uv run pytest -q`、`uv run ruff check .`。
- compose 変更時: `docker compose config`。
- フルスタック変更時: API key があれば `docker compose up --build` と `scripts/send_inquiry.sh`、Grafana/Tempo 手動確認。
- 既知ギャップ: live LLM trace shape は自動検証されていない。差分が trace 形状に触る場合はテスト追加か手動検証記録を求める。

## 既知の延期事項

過去レビュー台帳は `.superpowers/sdd/progress.md` にあります。次の項目は既知の軽微課題として扱い、今回の差分で悪化・固定化した場合に強く指摘します。

- `services/_shared/mcp_client_test.py` の MCP 起動待ちは `sleep(3)` で、readiness poll ではない。
- agent tests は span の存在確認が中心で、親子関係の明示検証が薄い。
- `returns-agent` の happy path で escalation が呼ばれないことの負検証は薄い。
- verification docs の span 図は、実際には triage の `chat` と downstream A2A hop が sibling になる点に注意が必要。
- compose の `depends_on` は healthcheck-gated ではなく `service_started` ベース。
- collector exporter 名の `otlphttp` alias は将来 `otlp_http` へ移行候補。

## Claude Code 実装で特に警戒する点

- 仕様の将来フェーズを一気に実装し、現在の Phase 2a パターンや docs と不整合になる。
- public wrapper の形を「きれいに」変えて、既存テストや Skill が前提にする API を壊す。
- tool 名、env 名、port、compose service 名の小さな不一致で E2E だけが壊れる。
- lint/test を通すために警告を広く握りつぶす、外部 API キーをテストに要求する、`.env` や生成物をコミット対象にする。
- 観測属性をマジックリテラルで増やす、あるいは内容キャプチャを既定 ON にする。
