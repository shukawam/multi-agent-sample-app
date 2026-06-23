---
name: review-claude-implementation
description: Use when reviewing implementation changes made by Claude Code in this repo — code review, PR review, diff audit, checking whether Claude Code followed the multi-agent/A2A/MCP/OTel architecture, or preparing review comments. Reviews must be in Japanese and focus on bugs, regressions, observability gaps, and missing tests.
---

# Claude Code 実装レビュー

この Skill は、Claude Code が実装した差分をレビューする時に使う。レビューコメントは必ず日本語で書く。コード、コマンド、ログ、属性名、サービス名は原文を保つ。

## まず読むもの

1. `AGENTS.md` — 応対言語と contributor guide。
2. `CLAUDE.md` — この repo の実装方針、落とし穴、既存 Skill。
3. `docs/review-guidelines.md` — 詳細なレビュー観点。
4. 差分に関係する設計仕様: `docs/specs/llm-observability-multi-agent-design.md`。
5. 必要に応じて `.superpowers/sdd/progress.md` — 過去レビューで既知の延期事項。
6. 差分に関係する既存 Skill:
   - agent/MCP 追加: `.claude/skills/new-agent/SKILL.md`
   - 計装変更: `.claude/skills/otel-genai-instrumentation/SKILL.md`
   - 検証: `.claude/skills/run-tests/SKILL.md`

## レビュー手順

1. `git status --short` と対象 diff を確認し、変更範囲を把握する。
2. 変更先の既存パターンを読む。agent は `graph.py` / `app.py` / `main.py` / `*_test.py`、MCP は `server.py` / `data.py` / `server_test.py`、共通処理は `services/_shared/`。
3. 仕様との差分を確認する。特に A2A 経路、MCP tool 名、env 名、port、compose service 名、OTel 属性名。
4. テストの妥当性を見る。happy path だけでなく、空結果、fallback、escalation、span 属性、必要なら親子関係を確認する。
5. 実行可能なら `uv run pytest -q` と `uv run ruff check .` を走らせる。compose 変更があれば `docker compose config` も走らせる。

## 重点チェック

- `services/_shared/` の public contract を壊していないか。
- `gen_ai.provider.name` など現在の OTel 属性名を使い、`gen_ai.system` を再導入していないか。
- LLM 内容キャプチャが既定 OFF のままか。
- MCP は `streamable-http` のままか。`call_tool()` の名前と `@mcp.tool()` wrapper 名が一致するか。
- `returns-agent` の unknown order は LLM を呼ばず escalation に委譲するか。
- テストが外部 API key やネットワークに依存していないか。
- Docker image、Python dependency、service URL、port が固定・整合しているか。

## 出力形式

レビュー依頼への回答は findings-first にする。

```text
重大度: [file:line] 問題の要約
理由、再現条件、期待される修正方針。
```

問題がない場合は「重大な指摘はありません」と明記し、残るリスクや未実行の検証だけを短く書く。
