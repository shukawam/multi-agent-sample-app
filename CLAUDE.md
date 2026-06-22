# CLAUDE.md

書籍「LLMアプリケーションのオブザーバビリティ」の**リファレンス実装**。SaaS/EC カスタマーサポートを題材に、独立サービスのマルチエージェント構成を **A2A** で連携し、ツールアクセスは **MCP**、LLM は **Kong AI Gateway** 経由でマルチプロバイダに振り分け、テレメトリを **OpenTelemetry** で集約して **汎用観測（Grafana LGTM）** と **LLM特化観測（Langfuse）** の両方で見る。教材なので「観測したくなる失敗モード」を意図的に仕込む。

**設計の正典は `docs/specs/llm-observability-multi-agent-design.md`。** 仕様の判断はそこを参照し、迷ったら更新する。

## アーキテクチャ（要約）

```
[User] → frontend-api ──A2A──► triage-agent ──A2A──► {billing,tech-support,returns}-agent ──A2A──► escalation-agent
                                                            │ LangGraph 内部ループ
                                                            ▼ MCP(streamable-http)
                                                      {kb,orders,billing,ticket,status}-mcp
   全エージェントの LLM 呼び出し → Kong AI Gateway → Anthropic / OpenAI
   全サービス/Kong/MCP → OTLP → OTel Collector ─┬─traces─► Tempo / Langfuse
                                                ├─metrics─► Prometheus
                                                └─logs───► Loki   （Grafana で可視化）
```

- **エージェント間 = A2A プロトコル**（JSON-RPC over HTTP, Agent Card）。**エージェント内部 = LangGraph**。**ツール = MCP**。
- 6 サービス（`services/`）+ 5 MCP サーバ（`mcp-servers/`）+ 観測スタック（`infra/`）。

## 技術スタック

- Python 3.12+ / LangGraph
- A2A: `a2a-sdk`（`[http-server,telemetry]` extra）
- MCP: `mcp`（FastMCP, `transport="streamable-http"`）
- Gateway: Kong AI Gateway（既定 `ai-proxy-advanced` / 再現用に OSS `ai-proxy` 2ルートも同梱、DB-less）
- 観測: `otel/opentelemetry-collector-contrib` + `grafana/otel-lgtm` + Langfuse（self-host）+ 任意 Phoenix
- 計装: **OTel ネイティブ計装 + 要所の手動スパン**を主軸（理由は下記スキル参照）

## リポジトリ構成

```
services/{frontend-api,triage-agent,billing-agent,tech-support-agent,returns-agent,escalation-agent}/
services/_shared/          # OTel初期化・A2A/MCPクライアント・計装ヘルパの共通ライブラリ
mcp-servers/{kb,orders,billing,ticket,status}-mcp/
infra/                     # docker-compose, otel-collector-config, kong/, grafana/, langfuse/
evals/                     # ゴールデンセット・評価ランナー
scripts/                   # シナリオ再現・負荷・問題ON/OFF切替
docs/specs/                # 設計仕様（正典）
```

各サービスは「1責務・明確な入出力・単独で起動&テスト可能」。OTel 初期化と計装ヘルパは `services/_shared/` に集約し、各サービスは薄く保つ。

## 開発ワークフロー（実装が進むにつれ固める）

- 起動: `docker compose -f infra/docker-compose.yaml up`
- Python 依存は `uv` を使う。Lint/format は `ruff`、テストは `pytest`。
- 観測確認: Grafana(Tempo) で 1 リクエストが frontend→triage→専門→MCP→LLM(Kong) まで **1 トレースに繋がる**こと、LLM スパンに `gen_ai.*`、MCP スパンに `mcp.*`/`gen_ai.tool.*` が付くこと。Langfuse にも同トレースが届くこと。

> 実装フェーズ1（最小骨格: frontend→triage→tech-support→kb-mcp）で 1 サービス分の「正解パターン」を確立したら、それを元に新サービス/新 MCP のスキャフォルド手順をスキル化する。今は雛形が無いので未作成。

## ⚠️ 落とし穴（「動いている標準」— ここを間違えやすい）

計装まわりは **`.claude/skills/otel-genai-instrumentation` を必ず参照**。特に:

- 属性名は **`gen_ai.provider.name`**（旧 `gen_ai.system` は改名済み。古い名前を書かない）。
- メッセージ内容キャプチャは**既定 OFF**。`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true` で opt-in。実験規約は `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`。
- OTel GenAI / MCP 規約は **Development（実験段階）**。正典は `open-telemetry/semantic-conventions-genai`。属性名はうろ覚えで書かず確認する。
- **Langfuse の OTLP は HTTP のみ（gRPC 非対応）**。exporter は HTTP に。
- MCP は **streamable-http** を使う（HTTP ヘッダで trace context 伝播できる）。stdio は伝播がアウトオブバンドになる点に注意。
- A2A に専用の OTel 属性名前空間は**まだ無い**。`a2a-sdk` の `telemetry` extra が出すスパン＋独自属性で補う。
- 依存ライブラリ・Docker イメージは **バージョン/タグを必ずピン留め**（`mcp` は v2 が近い、`a2a-sdk` は import パスが版で動く、`:latest` 禁止）。

## コーディング規約

- 既存ファイルの周辺コードに合わせる（命名・コメント量・イディオム）。
- 観測属性のキー文字列はマジックリテラルにせず `services/_shared/` の定数にまとめる。
- 仕込み問題（誤ルーティング/遅延/コスト急増 等）は**環境変数/設定フラグで ON/OFF**できる形で実装し、ハードコードしない。
