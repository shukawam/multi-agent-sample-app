"""billing-agent エントリポイント。

`python -m services.billing_agent.main` または Docker CMD で起動する。
OTel の初期化（TracerProvider / MeterProvider の設定と OTLP エクスポータの登録）を
サービス起動直後の最初の処理として行い、その後 uvicorn で ASGI アプリを起動する。

OTel 初期化を uvicorn.run() より先に呼ぶのは、初期化後に作られる LLM クライアントや
MCP クライアントが TracerProvider を参照するため。順序が逆になると計装が機能しない。
"""

import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.billing_agent.app import create_app

if __name__ == "__main__":
    # OTel の TracerProvider・MeterProvider を初期化し、OTLP エクスポータを登録する。
    # "billing-agent" はサービス名として OTLP のリソース属性に付与され、
    # Grafana / Tempo でフィルタリングする際のキーになる。
    init_telemetry("billing-agent")

    # PORT 環境変数で listen ポートを変更できる（デフォルト 9003）。
    # Docker Compose 側の ports 設定と合わせること。
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9003")))
