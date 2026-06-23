"""
ticket_mcp/data.py — チケットのインメモリストア。

TICKETS はプロセス起動時に空リストで初期化される。
ticket-mcp/server.py の create_ticket_record() がここへ追記し、ID 採番の基準にもなる。
プロセスを再起動するとすべてのチケットが消える（永続化は教材スコープ外）。
"""

TICKETS: list[dict] = []
