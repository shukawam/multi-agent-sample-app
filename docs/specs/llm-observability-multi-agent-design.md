# 設計仕様: マルチエージェント・カスタマーサポート基盤（LLMオブザーバビリティ教材）

## Context（なぜ作るか）

書籍「LLMアプリケーションのオブザーバビリティ」の出発点となるリファレンス実装を作る。目的は2つ:

1. **何が観測できるかを学ぶ** — トレース/メトリクス/ログ、OpenTelemetry GenAI セマンティック規約、MCP/A2A の計装ポイントを、現実に近い複雑なアプリ上で網羅的に体験する。
2. **改善サイクルの回し方を学ぶ** — 観測 → 問題特定 → 仮説 → 改善（プロンプト/モデルルーティング/検索パラメータ）→ 再計測、というループを実演する。

そのため、アプリは「観測したくなる失敗モードとチューニングポイントが自然に詰まっている」ことを最優先で設計する。題材は **SaaS/EC のカスタマーサポート自動化**。各エージェントを**独立サービス**に分割し、**A2A プロトコル**で連携、ツール/データアクセスは **MCP** に標準化、LLM アクセスは **Kong AI Gateway** 経由でマルチプロバイダに振り分ける。テレメトリは **OTel Collector** に集約し、**汎用観測（Grafana LGTM）** と **LLM特化観測（Langfuse）** の両方に振り分けて対比する。

リポジトリは新規（現状ディレクトリは空、git 未初期化）。

## Goals / Non-Goals

**Goals**
- 分散マルチエージェント構成で、サービス境界を越える trace context 伝播を体験できる。
- OTel GenAI セマンティック規約の主要属性・メトリクスを実際に出力し、可視化する。
- MCP ツール呼び出し / A2A 委譲を計装し、規約ベースの属性を付与する。
- 「汎用観測 vs LLM特化観測」「OTel GenAI規約 vs OpenInference」など、**規約の断片化**を対比教材として示せる。
- 意図的に仕込んだ問題（誤ルーティング、ハルシネーション、遅延、コスト急増、リトライ嵐、計装漏れ）を観測 → 改善できる。
- `docker compose up` で全スタックが立ち上がり、シナリオ再現スクリプトで負荷を流せる。

**Non-Goals**
- 本番運用品質の認証・マルチテナンシ・永続化（教材として最小限に留める）。
- 実在の外部 SaaS（Zendesk 等）への接続（模擬する）。
- フロントエンドの作り込み（最小の Web/CLI クライアントで十分）。

## アーキテクチャ

### サービス構成

| サービス | 役割 | LLM 役割割当 | A2A | MCP 依存 |
|---|---|---|---|---|
| `frontend-api` | 問い合わせ受付・ルートトレース起点・最小UI/CLI | – | A2A Client | – |
| `triage-agent` | 意図分類・ルーティング判断 | 安価モデル | Client | – |
| `billing-agent` | 課金・請求対応 | 標準モデル | Server | billing-mcp |
| `tech-support-agent` | 技術問い合わせ（RAG） | 高性能モデル | Server | kb-mcp, status-mcp |
| `returns-agent` | 返品・注文対応 | 標準モデル | Server | orders-mcp |
| `escalation-agent` | 人間引き継ぎ・チケット化 | 安価モデル | Server | ticket-mcp |

- **A2A チェーン**: `frontend-api → triage-agent → (専門エージェント) → 必要時 escalation-agent`。二次委譲によりトレースが多段になる。
- **エージェント内部**: LangGraph で「計画 → MCPツール呼び出し → 内省 → 応答」のループ。LangGraph ノード/エッジが子スパンになる。

### MCP サーバ（別プロセス）

`kb-mcp`（ドキュメントRAG/ベクトル検索）, `orders-mcp`（注文DB模擬）, `billing-mcp`（請求/サブスク模擬）, `ticket-mcp`（チケット作成/更新模擬）, `status-mcp`（サービス稼働状況模擬）。

- トランスポートは **streamable-http**（HTTP ヘッダで trace context 伝播できるため。stdio は伝播がアウトオブバンドになる点を本文で対比解説）。
- 各 MCP はインメモリ/SQLite の模擬データ + **遅延・エラーを注入できるスイッチ**を持つ（仕込み問題用）。

### データフロー

```
[User] → [frontend-api] ──A2A(JSON-RPC/HTTP)──► [triage-agent]
                                                    │ Agent Card 検出 + task 送信
            ┌───────────────────────────────────────┼───────────────────────────────┐
            ▼                                       ▼                               ▼
     [billing-agent]                       [tech-support-agent]               [returns-agent]
       │ LangGraph                           │ LangGraph                        │ LangGraph
       ▼ MCP(streamable-http)                ▼ MCP                              ▼ MCP
   [billing-mcp]                       [kb-mcp / status-mcp]                 [orders-mcp]
            └──────────────── 必要時 A2A エスカレーション ──────────────► [escalation-agent] → [ticket-mcp]

   全エージェントの LLM 呼び出し → [Kong AI Gateway] → Anthropic / OpenAI へ振り分け
```

### 観測アーキテクチャ

```
各サービス(OTel SDK計装) ┐
Kong AI Gateway          ├─OTLP─► [OTel Collector(contrib)] ─┬─traces─► Tempo ┐
MCPサーバ(計装)          ┘                                    │              ├─► Grafana
                                                              ├─traces─► Langfuse(gen_ai.* 一級取込)
                                                              ├─metrics─► Prometheus
                                                              └─logs───► Loki ┘
```

- Collector の traces パイプラインに **2つの exporter を並べてファンアウト**（Tempo と Langfuse）。
- ローカルは簡易化のため `grafana/otel-lgtm` オールインワンを LGTM 層に使い、その手前に `otel/opentelemetry-collector-contrib` を置いて二系統トレース振り分けを行う。
- **対比教材**: Phoenix（OpenInference, `llm.*`）をオプションで追加し、Langfuse（OTel GenAI, `gen_ai.usage.input_tokens`）と並置して規約の違いを見せる。

## 技術スタック（バージョンは執筆時に再確認・ピン留め）

- **言語/エージェント内部**: Python 3.12+, LangGraph（LangChain ベース）
- **A2A**: `a2a-sdk`（Linux Foundation, JSON-RPC over HTTP, Agent Card, `telemetry` extra）。`pip install "a2a-sdk[http-server,telemetry]"`
- **MCP**: `mcp`（FastMCP, `transport="streamable-http"`）。※ v2 がロードマップにあるためバージョンをピン留めする
- **ゲートウェイ**: Kong AI Gateway。**既定は `ai-proxy-advanced`**（複数プロバイダの balancer/failover が観測題材になるため。Enterprise）。**読者再現用フォールバックとして `ai-proxy` 2ルート構成**（OSS）も用意。`opentelemetry` + `prometheus`（`ai_metrics: true`, `log_statistics: true`）プラグインを有効化。DB-less（`KONG_DECLARATIVE_CONFIG`）
- **観測**: `otel/opentelemetry-collector-contrib` + `grafana/otel-lgtm`（Tempo/Loki/Prometheus/Grafana）+ Langfuse（self-host）+ 任意 Phoenix
- **計装方針**: 「OTel GenAI 規約を見せる本」なので、**OTel ネイティブ計装（`opentelemetry-instrumentation-*`）+ 要所の手動スパン**を主軸にする。LangGraph は一次 OTel 計装が無いため、LangChain 計装または `LANGSMITH_OTEL_ENABLED=true` 経由で取得。OpenInference / OpenLLMetry は「別系統の規約」として比較用に紹介
- **起動**: `docker compose`

### 計装で押さえる属性・メトリクス（OTel GenAI、いずれも Development ステータス）

- 識別/操作: `gen_ai.provider.name`（旧 `gen_ai.system` の改名）, `gen_ai.operation.name`（`chat` / `execute_tool` / `invoke_agent` 等）, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.response.finish_reasons`
- トークン: `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`（+ キャッシュ系）
- エージェント/ツール: `gen_ai.agent.name`/`id`, `gen_ai.tool.name`, `gen_ai.tool.call.id`
- MCP: `mcp.method.name`, `mcp.session.id`, `mcp.protocol.version`
- メトリクス: `gen_ai.client.token.usage`, `gen_ai.client.operation.duration`
- 内容キャプチャ: 既定 OFF。`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true` で opt-in（`gen_ai.input.messages` / `gen_ai.output.messages`）。実験規約は `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental`
- **本文で明示する「動いている標準」フラグ**: GenAI/MCP 規約は実験段階で専用リポジトリへ移動済み、`gen_ai.system→gen_ai.provider.name` 改名、内容キャプチャの events→attributes 移行、A2A 専用属性名前空間は未制定（独自に意味付け）。

## 仕込み問題と改善サイクル（書籍の章立てに対応）

各問題は環境変数/設定フラグで ON/OFF でき、観測 → 原因特定 → 改善 → 再計測を再現できる。

1. **誤ルーティング** — triage が曖昧入力を誤分類（プロンプト/分類しきい値の改善題材）
2. **RAG ハルシネーション** — kb-mcp 検索ヒット無しでも tech-support が回答生成（grounding/閾値の題材）
3. **MCP 遅延スパイク** — 特定ツールに注入遅延（タイムアウト/リトライ設計の題材）
4. **トークンコスト急増** — 無駄に長いコンテキスト/モデル選択ミス（Kong `ai_llm_*` メトリクス、ルーティング最適化の題材）
5. **リトライ嵐 / A2A タイムアウト** — 部分障害の伝播（サーキットブレーカ/バックオフの題材）
6. **trace context 伝播の抜け** — 計装漏れによるトレース分断（計装監査の題材。stdio MCP での伝播困難も対比）
7. **モデル振り分けの品質差** — マルチプロバイダ間のコスト/品質/レイテンシ比較（評価駆動のルーティング題材）

評価: `evals/` にオフライン eval セット（ゴールデン問い合わせ + 期待ルーティング/回答）と、オンライン品質シグナル（解決率・エスカレーション率の代理指標）を用意。

## リポジトリ構成（モノレポ）

```
services/
  frontend-api/        # 受付・ルートトレース起点
  triage-agent/
  billing-agent/
  tech-support-agent/
  returns-agent/
  escalation-agent/
  _shared/             # OTel初期化・A2A/MCPクライアント・計装ヘルパの共通ライブラリ
mcp-servers/
  kb-mcp/  orders-mcp/  billing-mcp/  ticket-mcp/  status-mcp/
compose.yaml           # docker compose（ルート、自動検出）
Dockerfile             # 全 Python サービス共通イメージ
.env.example           # ANTHROPIC_API_KEY 等（実体 .env は gitignore）
config/                # コンポーネント別設定（config/<component>/...）
  otel-collector/config.yaml
  kong/ (declarative kong.yml, ai-proxy / ai-proxy-advanced 両構成)
  grafana/ (dashboards, datasources)
  langfuse/  phoenix/(optional)
evals/                 # ゴールデンセット・評価ランナー
scripts/               # シナリオ再現・負荷・問題ON/OFF切替
docs/                  # 章立てと観測ガイド（書籍ドラフト連携）
```

**設計の境界づけ**: 各サービスは「1つの責務・明確な入出力（A2A メッセージ / MCP ツール）・独立して起動&テスト可能」を満たす。OTel 初期化と計装ヘルパは `services/_shared/` に一元化し、各サービスは薄く保つ。

## 実装フェーズ

1. **最小骨格**: `frontend-api → triage-agent → tech-support-agent → kb-mcp`、OTel 基本トレース + Collector + `grafana/otel-lgtm`。サービス間 trace context 伝播が Grafana で1本に繋がることを確認。
2. **全エージェント + A2A チェーン + Kong AI Gateway**: 残りのエージェント/MCP を追加、二次エスカレーション、LLM を Kong 経由に。
3. **観測フル装備**: GenAI 規約属性の付与、Kong の `gen_ai.*`/`ai_llm_*` 出力、Langfuse への振り分け、Grafana ダッシュボード、（任意）Phoenix 対比。
4. **仕込み問題 + 評価 + 改善サイクル**: 問題スイッチ、`evals/`、シナリオスクリプト、章立てドキュメント。

## 検証（エンドツーエンド）

- `docker compose up` で全スタック起動 → `frontend-api` に問い合わせを投げる。
- **トレース**: Grafana(Tempo) で1リクエストが frontend → triage → 専門 → MCP → LLM(Kong) まで1トレースに繋がる。各 LLM スパンに `gen_ai.*`、MCP スパンに `mcp.*`/`gen_ai.tool.*` が付与されている。
- **LLM特化**: 同じトレースが Langfuse に届き、トークン/モデル/（opt-in時）プロンプト内容が見える。Phoenix を入れた場合は `gen_ai.*` と `llm.*` の差を並置。
- **メトリクス**: Prometheus に `gen_ai.client.token.usage` と Kong `ai_llm_tokens_total` / `ai_llm_cost_total` が出る。
- **改善サイクル**: 問題スイッチを ON → ダッシュボード/トレースで症状を観測 → 改善（プロンプト/ルーティング/閾値）→ 同シナリオ再実行で改善を再計測。
- **eval**: `evals/` ランナーでゴールデンセットを流し、ルーティング正解率・回答品質の前後比較を出力。

## 主要なリスク / 動いている標準（執筆時に再確認）

- OTel GenAI / MCP 規約は **Development（実験段階）** で属性名が変わりうる。専用リポジトリ `open-telemetry/semantic-conventions-genai` を正とし、バージョンをピン留め。
- `a2a-sdk` の import パス・スパン名はマイナー版で変化。公式 `a2a-samples` で検証。
- `mcp` SDK は v2 が近い。バージョン固定。
- Kong `ai-proxy-advanced` は Enterprise。読者再現性のため OSS `ai-proxy` 2ルート版も同梱。
- Langfuse の OTLP は **HTTP のみ（gRPC 非対応）**。exporter は HTTP に。
- Docker イメージは `:latest` を避けタグ固定。

---

## 参考（裏取り済みの一次情報）

- A2A / Linux Foundation: https://github.com/a2aproject/A2A , https://pypi.org/project/a2a-sdk/ , https://a2a-protocol.org/latest/sdk/python/
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk , https://modelcontextprotocol.io/specification/2025-03-26/basic/transports
- OTel GenAI / MCP 規約: https://github.com/open-telemetry/semantic-conventions-genai , https://opentelemetry.io/docs/specs/semconv/gen-ai/ , https://opentelemetry.io/docs/specs/semconv/registry/attributes/mcp/
- OTel GenAI 解説: https://opentelemetry.io/blog/2026/genai-observability/
- Python 計装: https://pypi.org/project/opentelemetry-instrumentation-langchain/ , https://github.com/Arize-ai/openinference , https://github.com/traceloop/openllmetry
- Kong AI Gateway: https://developer.konghq.com/plugins/ai-proxy-advanced/ , https://developer.konghq.com/ai-gateway/monitor-ai-llm-metrics/ , https://developer.konghq.com/plugins/opentelemetry/
- Langfuse / Phoenix: https://langfuse.com/integrations/native/opentelemetry , https://arize.com/docs/phoenix/tracing/llm-traces
- 観測スタック: https://github.com/grafana/docker-otel-lgtm , https://grafana.com/docs/loki/latest/send-data/otel/
