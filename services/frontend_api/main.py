"""frontend-api エントリポイント。

OTel を初期化してから uvicorn でサービスを起動する。
init_telemetry を最初に呼ぶことで、以降の LLM・A2A 呼び出しが
すべて計装済みの TracerProvider / MeterProvider を通る。
"""

import os

import uvicorn

from services._shared.a2a_client import AgentClient
from services._shared.obs.telemetry import init_telemetry
from services.frontend_api.app import create_app

if __name__ == "__main__":
    # サービス名 "frontend-api" は OTLP の resource.service.name 属性になる。
    # Grafana Tempo や Loki でサービスを絞り込む際のキーになる。
    init_telemetry("frontend-api")

    # triage エージェントの URL は環境変数で注入。docker compose では
    # サービス名 "triage-agent" がホスト名として解決される。
    triage = AgentClient(os.environ["TRIAGE_URL"])

    uvicorn.run(create_app(triage), host="0.0.0.0", port=int(os.getenv("PORT", "9000")))
