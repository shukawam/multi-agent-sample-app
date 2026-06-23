"""ルーティング評価（eval）用のゴールデンセット。

問い合わせ文字列と、triage-agent が選ぶべき専門エージェントルートを対にしたリスト。
ここに定義された「正解」が評価の基準（ground truth）になる。
実際の LLM やネットワークには依存しないため、CI でも API キー不要で実行できる。
"""

# ゴールデン入力: 問い合わせ → 期待されるルート（"tech" / "billing" / "returns"）のマッピング。
# 各カテゴリから 3 件ずつ用意し、ルーティング精度を均等に評価できるようにしている。
ROUTING_GOLDEN = [
    # テクニカルサポート系: ログイン・API・Webhook などシステム操作に関する問い合わせ
    {"inquiry": "I can't log in, password reset isn't working", "expected_route": "tech"},
    {"inquiry": "My webhook returns a 500 error", "expected_route": "tech"},
    {"inquiry": "How do I configure the API rate limit?", "expected_route": "tech"},
    # 請求系: 二重請求・請求書・サブスクリプション解約など金銭に関する問い合わせ
    {"inquiry": "Why was I charged twice this month?", "expected_route": "billing"},
    {"inquiry": "I need a copy of invoice inv-1002", "expected_route": "billing"},
    {"inquiry": "Cancel my subscription and refund the last payment", "expected_route": "billing"},
    # 返品系: 注文返品・商品損傷・返金状況に関する問い合わせ
    {"inquiry": "I want to return order ord-100", "expected_route": "returns"},
    {"inquiry": "The item I received is damaged, how do I send it back?",
     "expected_route": "returns"},
    {"inquiry": "Where is my refund for the returned gadget?", "expected_route": "returns"},
]
