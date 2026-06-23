"""
orders_mcp/data.py — 注文のサンプルデータ。

ORDERS はインメモリの注文リスト。
ord-100（delivered）は返品フロー、ord-101（shipped）は配送追跡フローの教材シナリオで使われる。
存在しない注文 ID（例: ord-999）を検索すると空リストが返り、
returns-agent の「空結果 → エスカレーション」シナリオを発火させられる。
"""

ORDERS = [
    {"order_id": "ord-100", "item": "Widget Pro", "status": "delivered",
     "keywords": ["widget", "return", "refund"]},
    {"order_id": "ord-101", "item": "Gadget Mini", "status": "shipped",
     "keywords": ["gadget", "tracking"]},
]
