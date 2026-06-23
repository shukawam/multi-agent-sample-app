"""
billing_mcp/data.py — 請求書のサンプルデータ。

INVOICES はインメモリの請求書リスト。
acct-001 は paid / overdue の2件を持ち、overdue の挙動を確認する教材シナリオで使われる。
本番相当では DB に置き換えるが、教材用途ではここに直書きする。
"""

INVOICES = [
    {"account_id": "acct-001", "invoice_id": "inv-1001", "amount": 49.0,
     "status": "paid", "keywords": ["subscription", "monthly"]},
    {"account_id": "acct-001", "invoice_id": "inv-1002", "amount": 49.0,
     "status": "overdue", "keywords": ["subscription", "monthly", "late"]},
    {"account_id": "acct-002", "invoice_id": "inv-2001", "amount": 199.0,
     "status": "paid", "keywords": ["annual", "enterprise"]},
]
