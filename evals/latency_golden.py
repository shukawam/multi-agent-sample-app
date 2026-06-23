"""レイテンシ評価（eval）用のゴールデンセット。

予算（budget_s）に対してエンドツーエンドのレスポンス時間を計測するための問い合わせ一覧。
いずれも KB に情報がある問い合わせ（in-KB）なので、tech-support ハンドラが
「KB 検索 → LLM 回答」のフルパスを通る。このパスに SEED_MCP_LATENCY フォルトが乗るため、
仕込みレイテンシの影響を確認しやすい。
"""

# レイテンシ計測用の問い合わせリスト。in-KB フレーズを使うことでフルパスが実行される。
LATENCY_GOLDEN = [
    "How do I reset my password?",
    "How do I configure a webhook?",
    "What is the API rate limit?",
]
