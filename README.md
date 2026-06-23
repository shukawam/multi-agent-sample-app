# multi-agent-sample-app

書籍「**LLMアプリケーションのオブザーバビリティ**」のリファレンス実装。SaaS/EC のカスタマーサポートを題材に、独立サービスのマルチエージェント構成を **A2A** で連携し、ツールアクセスは **MCP**、LLM は **Kong AI Gateway** 経由、テレメトリは **OpenTelemetry** で集約して **汎用観測（Grafana LGTM）** と **LLM特化観測（Langfuse）** の両方で見る。教材なので「観測したくなる失敗モード」を意図的に仕込んでいる。

> 設計の正典は [`docs/specs/llm-observability-multi-agent-design.md`](docs/specs/llm-observability-multi-agent-design.md)。プロジェクトの作業ルールは [`CLAUDE.md`](CLAUDE.md) を参照。

## アーキテクチャ（要約）

```txt
[User] → frontend-api ──A2A──► triage-agent ──A2A──► {billing,tech-support,returns}-agent ──A2A──► escalation-agent
                                                            │ LangGraph 内部ループ
                                                            ▼ MCP(streamable-http)
                                                      {kb,orders,billing,ticket}-mcp
   全エージェントの LLM 呼び出し → Kong AI Gateway → Anthropic / OpenAI
   全サービス/Kong/MCP → OTLP → OTel Collector ─┬─traces─► Tempo / Langfuse
                                                ├─metrics─► Prometheus
                                                └─logs───► Loki   （Grafana で可視化）
```

- **エージェント間 = A2A プロトコル**（JSON-RPC over HTTP）／**エージェント内部 = LangGraph**／**ツール = MCP**。
- 6 サービス（`services/`）+ 4 MCP サーバ（`mcp_servers/`）+ 観測スタック（`compose.yaml` + `config/`）。

## 必要なもの

- Docker / Docker Compose
- `ANTHROPIC_API_KEY`（問い合わせチェーンを最後まで動かすのに必須）
- （任意）`OPENAI_API_KEY` — マルチプロバイダ振り分けを試す場合
- ローカル開発・テストには [`uv`](https://docs.astral.sh/uv/)（Python 3.12+）

## クイックスタート（初回起動）

```bash
# 1. 環境変数を用意（.env は gitignore 対象）
cp .env.example .env
# .env を編集して ANTHROPIC_API_KEY=sk-ant-... を設定

# 2. フルスタック起動（compose.yaml はルートで自動検出、.env も自動読込）
docker compose up --build -d

# 3. 起動確認 — すべて Up になること
docker compose ps

# 4. 問い合わせを 1 件流す（:9000 の POST /inquiries）
bash scripts/send_inquiry.sh
```

`send_inquiry.sh` は「パスワードリセット方法は？」という技術系の問い合わせを送る。応答 JSON が返り、同時に 1 リクエストが frontend → triage → 専門エージェント → MCP → LLM まで **1 トレース** としてテレメトリに記録される。

> このデフォルト起動には **Langfuse は含まれない**（Compose profile `langfuse` 配下のため）。LLM 特化観測も見たい場合は `docker compose --profile langfuse up --build -d` で起動する。詳細は後述の「[Langfuse](#langfuselm-特化観測)」。

ルートごとの挙動を試すには、テキストを変えて投げる:

```bash
curl -s http://localhost:9000/inquiries -H 'content-type: application/json' \
  -d '{"text": "請求が二重に引き落とされた。アカウントは acct-001"}'        # → billing
curl -s http://localhost:9000/inquiries -H 'content-type: application/json' \
  -d '{"text": "注文 ord-100 を返品したい"}'                                # → returns
curl -s http://localhost:9000/inquiries -H 'content-type: application/json' \
  -d '{"text": "注文 ord-999 を返品したい"}'                                # → returns→escalation（未知の注文）
```

最後の「未知の注文」は returns → escalation の二次 A2A 委譲を発生させ、最も深いトレース（`… invoke_agent returns-agent → invoke_agent escalation-agent → execute_tool create_ticket`）になる。

## アクセスポイント

| URL                   | 用途                                                                 |
| --------------------- | -------------------------------------------------------------------- |
| http://localhost:9000 | **frontend-api** — 問い合わせ受付（`POST /inquiries`、トレース起点） |
| http://localhost:3000 | **Grafana** — 汎用観測（Tempo / Prometheus / Loki）                  |
| http://localhost:3001 | **Langfuse** — LLM 特化観測（self-host、`--profile langfuse` で起動）|
| http://localhost:3200 | **Tempo HTTP API** — トレース検索（API 直叩き用）                    |
| http://localhost:4318 | **OTel Collector** — OTLP/HTTP 受信口                                |
| http://localhost:9090 | Langfuse 用 MinIO コンソール                                         |

> エージェント（triage/各専門/escalation）・MCP サーバ・Kong は compose ネットワーク内部のみで、ホストには公開していない。

## トレースを確認する

### Grafana / Tempo（汎用観測）

1. http://localhost:3000 → **Explore** → データソース **Tempo** → Search（直近 5 分）
2. `POST /inquiries` を根に持つトレースを開く
3. 次を確認:
   - frontend → triage → 専門 → MCP `execute_tool` → `chat` まで **スパンが 1 トレースに連結**していること
   - LLM スパンに `gen_ai.*`、MCP スパンに `mcp.method.name` / `gen_ai.tool.*` が付くこと
4. Dashboards に同梱の `GenAI Client` / `Kong AI Gateway` ダッシュボードあり（`config/grafana/dashboards/`）

### Langfuse（LLM 特化観測）

> **Langfuse は Compose profile `langfuse` 配下なので、デフォルトの `docker compose up` では起動しない。** 関連 6 コンテナ（postgres / clickhouse / minio / redis / worker / web）が重いため、必要なときだけ profile を有効にして立ち上げる。

```bash
# Langfuse も含めて起動（profile を明示）
docker compose --profile langfuse up --build -d

# すでにスタックが動いている場合、Langfuse だけ追加で起動
docker compose --profile langfuse up -d
```

`.env` に `COMPOSE_PROFILES=langfuse` を書いておけば、以降は `docker compose up` だけで自動的に含まれる。

起動後 http://localhost:3001 を開き、同じ OTel データが `gen_ai.*` を一級市民として取り込まれた形で見えることを Tempo と対比する。初回はサインアップ後、`.env` の `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY`（dev 用ダミー）に対応するプロジェクト設定が必要。

停止時も profile を付ける:

```bash
docker compose --profile langfuse down       # Langfuse 含め停止
docker compose --profile langfuse down -v    # ボリュームごと削除
```

各フェーズの詳細な確認手順は `docs/phase*-verification.md` を参照。

## 仕込み問題（観測の練習）

教材として、誤ルーティング・遅延・コスト急増などを**環境変数/設定フラグで ON/OFF** できる形で仕込んでいる。例: `SEED_MISROUTING` を有効にして triage の誤ルーティングを起こし、ルーティング精度を計測 → 改善 → 再計測するサイクルを [`docs/phase4a-improvement-cycle.md`](docs/phase4a-improvement-cycle.md) で実演する。ルーティング評価ハーネスは `evals/run_routing_eval.py`。

## ローカル開発

```bash
uv run pytest          # テスト
uv run ruff check .    # Lint
```

（`.claude/skills/run-tests` でまとめて実行できる）

## 停止 / クリーンアップ

```bash
docker compose down       # 停止
docker compose down -v    # ボリュームごと削除（Langfuse の DB 等も消える）
```

### API キー無しで動かす（テレメトリ基盤のみ）

LLM キーが無くても、collector → Tempo の**テレメトリ背骨**だけは検証できる:

```bash
docker compose up -d otel-collector lgtm
```

`localhost:4318` に任意の OTLP スパンを送り、Tempo を直接クエリして確認する（`docs/phase1-verification.md` 参照）。

## リポジトリ構成

```
compose.yaml               # docker compose（ルートで自動検出）
Dockerfile                 # 全 Python サービス共通イメージ
.env.example               # ANTHROPIC_API_KEY 等（実体 .env は gitignore）
config/<component>/        # コンポーネント別設定（otel-collector / kong / grafana）
services/                  # frontend_api, triage_agent, {billing,tech_support,returns,escalation}_agent
services/_shared/          # OTel 初期化・A2A/MCP クライアント・計装ヘルパの共通ライブラリ
mcp_servers/               # kb / billing / orders / ticket MCP サーバ
evals/                     # ルーティング精度などの評価ハーネス
scripts/                   # send_inquiry.sh ほか
docs/specs/                # 設計仕様（正典）
docs/plans/                # 各フェーズ実装計画
docs/phase*-verification.md# 各フェーズの確認手順
```
