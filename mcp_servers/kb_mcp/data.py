"""
kb_mcp/data.py — ナレッジベースの静的データ。

KB_DOCS はインメモリのサポート記事リスト。
本番相当では外部 DB や検索エンジンに置き換えるが、教材用途ではここに直書きする。
データ行自体は自明なのでコメントは付けない。
"""

KB_DOCS = [
    {"id": "kb-1", "title": "How to reset your password",
     "text": "Go to settings, click reset password, check your email.",
     "keywords": ["password", "reset", "login"]},
    {"id": "kb-2", "title": "Configuring webhooks",
     "text": "Webhooks are configured under integrations. Provide an HTTPS URL.",
     "keywords": ["webhook", "integration", "api"]},
    {"id": "kb-3", "title": "Rate limits explained",
     "text": "The API allows 100 requests per minute by default.",
     "keywords": ["rate limit", "api", "429"]},
]
