"""コスト評価（eval）用のゴールデンセット。

トークン予算を超えるプロンプト膨張（SEED_COST_BLOAT フォルト）を検出するための問い合わせ一覧。
KB に情報がある問い合わせ（in-KB）を選ぶことで、
「KB コンテキストをプロンプトに含める」フルパスのトークン数を計測できる。
"""

# トークン予算チェック用の問い合わせリスト。in-KB なので KB ドキュメントがプロンプトに埋め込まれる。
COST_GOLDEN = [
    "How do I reset my password?",
    "How do I configure a webhook?",
    "What is the API rate limit?",
]
