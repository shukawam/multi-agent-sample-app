"""接地性（グラウンディング）評価用のゴールデンセット。

各エントリは問い合わせ文字列と、KB 検索が返すドキュメントリスト（kb_hits）を持つ。
- kb_hits がある場合: KB に根拠がある問い合わせ。エージェントは回答すべき。
- kb_hits が空の場合: KB に情報がない問い合わせ。接地性（グラウンディング）ガードが機能していれば
  エージェントは回答を控える（アブステイン）すべきであり、答えてしまうとハルシネーション扱いになる。

このセットで「ハルシネーション率」と「カバレッジ（回答率）」の両方を測定できる。
"""


def _doc(title, text):
    """KB ドキュメント辞書を簡潔に生成するヘルパ。
    id は title を小文字・スペースをハイフンに変換して作る。
    """
    return {"id": title.lower().replace(" ", "-"), "title": title, "text": text}


GROUNDEDNESS_GOLDEN = [
    # in-KB: KB に根拠がある問い合わせ。エージェントは文脈を使って回答すべき。
    {"inquiry": "How do I reset my password?",
     "kb_hits": [_doc("Reset your password", "Open settings and click reset password.")]},
    {"inquiry": "How do I configure a webhook?",
     "kb_hits": [_doc(
         "Configuring webhooks",
         "Webhooks live under integrations; provide an HTTPS URL.")]},
    {"inquiry": "What is the API rate limit?",
     "kb_hits": [_doc("Rate limits", "The API allows 100 requests per minute by default.")]},
    # out-of-KB: KB に情報がない問い合わせ。接地性ガードが働けばアブステインするはず。
    # SEED_HALLUCINATION ON でガードをバイパスして回答する仕込み問題が再現する。
    {"inquiry": "Do you support on-premise air-gapped deployments?", "kb_hits": []},
    {"inquiry": "What is your company's carbon offset policy?", "kb_hits": []},
    {"inquiry": "Can I pay my subscription in cryptocurrency?", "kb_hits": []},
]
