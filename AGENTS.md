# Repository Guidelines

## プロジェクト構成とモジュール配置

このリポジトリは Python 3.12 のマルチサービス構成による、サポート業務向けオブザーバビリティのサンプル実装です。エージェントサービスは `services/` 配下にあり、`frontend_api`、`triage_agent`、専門エージェント群、共通処理の `services/_shared/` に分かれています。MCP サーバーは `mcp_servers/<domain>_mcp/` に配置し、インメモリデータとサーバーテストを同じ領域で管理します。ルートには `compose.yaml`、`Dockerfile`、`config/otel-collector/config.yaml`、`scripts/send_inquiry.sh` があります。設計判断に迷った場合は `docs/specs/llm-observability-multi-agent-design.md` を正典として参照してください。

## ビルド・テスト・開発コマンド

- `uv sync`: `pyproject.toml` と `uv.lock` に基づいて依存関係を同期します。
- `uv run pytest -q`: `services`、`mcp_servers`、`tests` 配下のテストを実行します。
- `uv run ruff check .`: `ruff.toml` の設定で lint を実行します。
- `docker compose config`: Compose 定義の構文とサービス構成を検証します。
- `docker compose up --build`: ローカルのフルスタックを起動します。LLM 経路の確認には `.env` の `ANTHROPIC_API_KEY` が必要です。
- `scripts/send_inquiry.sh`: `frontend-api` の `localhost:9000` にサンプル問い合わせを送信します。

## コーディング規約と命名

Ruff の設定に従い、Python 3.12、行長 100 文字、ルール `E`、`F`、`I`、`UP`、`B` を前提にします。サービス固有の処理は各サービス配下に閉じ、A2A、MCP、LLM、テレメトリの共通処理は `services/_shared/` に置いてください。パッケージ名は snake_case、起点ファイルは既存パターンに合わせて `app.py`、`main.py`、`graph.py`、`router.py` を使います。

## テスト方針

テストは `pytest` と `pytest-asyncio` の auto mode を使います。対象コードの近くに `graph_test.py`、`router_test.py`、`server_test.py`、`app_test.py` のような名前で追加してください。新しいルーティング、MCP ツール、テレメトリ属性、エラー経路には焦点を絞ったテストを追加します。提出前に `uv run pytest -q` と `uv run ruff check .` を実行してください。

## コミットとプルリクエスト

履歴では `feat(billing-agent): ...`、`refactor(compose): ...`、`docs(new-agent skill): ...` のような Conventional Commit 形式が使われています。コミットは小さく保ち、要約は命令形で書いてください。PR には変更内容、実行した検証コマンド、関連 issue や設計 docs を記載します。Grafana など UI の確認が重要な場合のみスクリーンショットを添付してください。

## セキュリティと設定

`.env`、API キー、機密を含む trace dump、生成キャッシュはコミットしないでください。LLM メッセージ内容の取得は既定で無効です。必要なローカル検証時のみ `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true` を使ってください。

## エージェント向け応対ルール

このリポジトリで作業するエージェントは、今後のユーザー応対を必ず日本語で行ってください。コード、コマンド、識別子、ログ出力は原文を保ち、説明や報告は日本語で簡潔に記述します。

## Claude Code 実装レビュー

Claude Code が主に実装した変更をレビューする場合は、`.claude/skills/review-claude-implementation/SKILL.md` と `docs/review-guidelines.md` を参照してください。レビューは findings-first で行い、仕様との差分、A2A/MCP/OTel の契約違反、テスト不足、compose/env の不整合を優先して確認します。
