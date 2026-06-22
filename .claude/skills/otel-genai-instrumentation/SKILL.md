---
name: otel-genai-instrumentation
description: Use when adding or editing OpenTelemetry instrumentation in this repo — LLM calls, agent/tool spans, MCP servers, A2A calls, or wiring the OTel SDK/exporters. Encodes the CURRENT (mid-2026) GenAI/MCP semantic-convention attribute names and the gotchas, because these conventions are experimental and easy to get wrong from memory.
---

# OTel GenAI / MCP / A2A 計装ガイド（本リポジトリ用）

この本の主役は OpenTelemetry の正しい計装。規約は **Development（実験段階）** で動いているため、**うろ覚えで属性名を書かない**。正典は `open-telemetry/semantic-conventions-genai`。

## まず方針

- **OTel ネイティブ計装（`opentelemetry-instrumentation-*`）+ 要所の手動スパン**を主軸にする。`gen_ai.*` 規約をそのまま見せたいから。
- OpenInference（Arize, `llm.*`）/ OpenLLMetry（Traceloop）は **別系統の規約**として比較・対比用に使う。混ぜて「正解」として書かない。
- LangGraph に一次 OTel 計装は無い。**LangChain 計装** か `LANGSMITH_OTEL_ENABLED=true` 経由で取得する。
- 属性キー文字列は `services/_shared/` の定数に集約（マジックリテラル禁止）。

## 絶対に間違えない要点（チェックリスト）

1. プロバイダ識別は **`gen_ai.provider.name`**（旧 `gen_ai.system` は改名済み → 使わない）。値: `anthropic` / `openai` など。
2. メッセージ内容キャプチャは **既定 OFF**。opt-in は env `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true`。実験規約全体の opt-in は `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`。
3. 内容は **opt-in 属性** `gen_ai.input.messages` / `gen_ai.output.messages` / `gen_ai.system_instructions`（構造化優先）。PII・サイズ大に注意。本番既定 OFF、dev/eval で選択的に ON。
4. Langfuse の OTLP は **HTTP のみ（gRPC 不可）**。exporter は `otlphttp` 系。
5. MCP は **streamable-http** で trace context（W3C `traceparent`/`tracestate`）を HTTP ヘッダ伝播。stdio は伝播がアウトオブバンド（args/metadata に載せる）になる点を明示。
6. 依存・イメージは**バージョン/タグ固定**。

## LLM 呼び出しスパン（GenAI 規約）

- span 名: `{gen_ai.operation.name} {gen_ai.request.model}`（例 `chat claude-...`）。
- 操作: `gen_ai.operation.name` ∈ `chat` / `text_completion` / `embeddings` / `execute_tool` / `invoke_agent` / `create_agent` …
- 識別: `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.response.id`, `gen_ai.response.finish_reasons`（配列）。
- リクエスト param: `gen_ai.request.temperature` / `top_p` / `top_k` / `max_tokens` / `frequency_penalty` / `presence_penalty` / `seed` / `stream`。
- トークン: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`（+ キャッシュ系 `gen_ai.usage.cache_read.input_tokens` 等）。

## エージェント / ツール（マルチエージェント）

- `invoke_agent` スパンの下に `chat`（LLM）と `execute_tool`（ツール）の子スパンがぶら下がる構造。
- エージェント: `gen_ai.agent.name`, `gen_ai.agent.id`, `gen_ai.agent.description`。
- ツール: `gen_ai.tool.name`, `gen_ai.tool.call.id`, `gen_ai.tool.type`（`function`/`extension`/`datastore`）, 任意で `gen_ai.tool.call.arguments` / `gen_ai.tool.call.result`（機微情報注意）。SpanKind=INTERNAL。
- **多エージェントは専用属性ではなく trace context 伝播で表現**（A2A 境界をまたいで親子が繋がる）。

## MCP 計装

- MCP 専用属性: `mcp.method.name`（`tools/call` 等）, `mcp.session.id`, `mcp.protocol.version`, `mcp.resource.uri`, 加えて `network.transport` / `network.protocol.name`。
- ツール実行自体は GenAI 側 `gen_ai.operation.name=execute_tool` + `gen_ai.tool.*` を使う。
- SDK（`mcp`）に OTel は内蔵されていない → **手動スパン or 共通ヘルパ**で付与。streamable-http なら標準 HTTP 計装が `traceparent` を注入/抽出してくれる。

## A2A 計装

- `a2a-sdk` の `telemetry` extra（`opentelemetry-api/sdk` を導入）が `a2a.client.*` / `a2a.agent.*` / `a2a.task.*` 系スパンを生成し、**`traceparent`/`tracestate` をクライアント→サーバ HTTP 境界で伝播**する（これで複数エージェントが 1 トレースに繋がる）。
- 無効化は `DISABLE_OTEL_INSTRUMENTATION=true`。標準 env（`OTEL_SERVICE_NAME` 等）が効く。
- A2A 専用の OTel 属性名前空間は**未制定**。独自属性を足す場合は `services/_shared/` の定数にまとめ、命名規約を本文で説明する（規約づくりの体験として）。

## メトリクス

- `gen_ai.client.token.usage`（Histogram, `{token}`, `gen_ai.token.type` で input/output 区別）
- `gen_ai.client.operation.duration`（Histogram, `s`）, ストリーミングは `gen_ai.client.operation.time_to_first_chunk` など。
- Kong AI Gateway 側（`prometheus` プラグイン + `ai_metrics: true`, `log_statistics: true`）: `ai_llm_tokens_total` / `ai_llm_cost_total` / `ai_llm_requests_total` / `ai_llm_provider_latency`（ラベル `ai_provider` / `ai_model`）。

## 迷ったら

属性名・ステータスは記憶ではなく一次情報を確認する:
- https://github.com/open-telemetry/semantic-conventions-genai
- https://opentelemetry.io/docs/specs/semconv/gen-ai/
- https://opentelemetry.io/docs/specs/semconv/registry/attributes/mcp/
- https://langfuse.com/integrations/native/opentelemetry
