"""OTel GenAI / MCP セマンティック規約の属性名・メトリクス名の定数集。

OpenTelemetry Semantic Conventions for GenAI (Development/実験段階) で定義された
属性名を文字列定数として集約する。コード中でマジックリテラルを使わずここを参照することで、
規約改訂時に一か所を直すだけで済む。

参照規約: https://opentelemetry.io/docs/specs/semconv/gen-ai/
"""

# ─── GenAI プロバイダ / オペレーション ───────────────────────────────────────────────
# 呼び出した LLM プロバイダ名。例: "anthropic", "openai", "fake"
# ※ 旧名 "gen_ai.system" から改名済み。古い名前は使わないこと。
GEN_AI_PROVIDER_NAME = "gen_ai.provider.name"

# 実行したオペレーション種別。チャット補完の場合は常に "chat"。
GEN_AI_OPERATION_NAME = "gen_ai.operation.name"

# ─── リクエスト / レスポンスのモデル情報 ─────────────────────────────────────────────
# リクエスト時に指定したモデル ID（例: "claude-3-5-haiku-20241022"）
GEN_AI_REQUEST_MODEL = "gen_ai.request.model"

# レスポンスに含まれる実際のモデル ID。ゲートウェイ経由の場合、
# リクエスト値と異なることがある（ゲートウェイがモデルを差し替えた場合）。
GEN_AI_RESPONSE_MODEL = "gen_ai.response.model"

# 生成終了理由の配列。例: ["stop"], ["max_tokens"]
GEN_AI_RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"

# ─── トークン使用量 ────────────────────────────────────────────────────────────────
# プロンプトに含まれた入力トークン数
GEN_AI_USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"

# モデルが生成した出力トークン数
GEN_AI_USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"

# ─── エージェント / ツール識別 ────────────────────────────────────────────────────
# エージェントの識別名。A2A Agent Card の name フィールドと対応させる。
GEN_AI_AGENT_NAME = "gen_ai.agent.name"

# MCP または関数ツール呼び出し時のツール名。`@mcp.tool()` 関数名と一致させる必要がある。
GEN_AI_TOOL_NAME = "gen_ai.tool.name"

# ─── メッセージ内容キャプチャ（既定 OFF・opt-in） ─────────────────────────────────────
# システム＋ユーザープロンプトを JSON 文字列としてスパンに添付する属性。
# 個人情報・機密情報を含む可能性があるため、環境変数
# OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true で明示的に有効化する。
GEN_AI_INPUT_MESSAGES = "gen_ai.input.messages"

# LLM の応答テキストをスパンに添付する属性（同じく opt-in）。
GEN_AI_OUTPUT_MESSAGES = "gen_ai.output.messages"

# ─── MCP 属性 ─────────────────────────────────────────────────────────────────────
# MCP プロトコルのメソッド名。例: "tools/call", "tools/list"
MCP_METHOD_NAME = "mcp.method.name"

# MCP セッション識別子（将来の拡張用。現在は付与しない実装もある）
MCP_SESSION_ID = "mcp.session.id"

# ─── メトリクス用ラベル ────────────────────────────────────────────────────────────
# gen_ai.client.token.usage ヒストグラムのトークン種別ラベル。値は "input" / "output"。
GEN_AI_TOKEN_TYPE = "gen_ai.token.type"

# ─── メトリクス名 ─────────────────────────────────────────────────────────────────
# GenAI クライアントが消費したトークン数のヒストグラム。
# 単位: {token}。GEN_AI_TOKEN_TYPE ラベルで入力／出力を区別する。
METRIC_GEN_AI_CLIENT_TOKEN_USAGE = "gen_ai.client.token.usage"

# GenAI クライアントのオペレーション所要時間のヒストグラム。単位: s（秒）。
# LLM 呼び出しのレイテンシ分布を把握するために使う。
METRIC_GEN_AI_CLIENT_OPERATION_DURATION = "gen_ai.client.operation.duration"

# ─── アプリ固有属性（カスタム） ───────────────────────────────────────────────────
# triage-agent が振り分けたルーティング先の名前。例: "billing", "tech_support"
SUPPORT_ROUTE = "support.route"

# 現在アクティブな仕込み問題の名前。例: "misrouting", "mcp_latency"
# 観測ダッシュボードでどの仕込み問題が実行中かを確認するために付与する。
SUPPORT_FAULT = "support.fault"

# ナレッジベース検索でヒットしたドキュメント件数。
# 0 件の場合はエスカレーション判断の根拠になる。
SUPPORT_KB_HITS = "support.kb_hits"
