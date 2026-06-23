"""tech-support エージェントのエントリポイント。

OTel を初期化してから uvicorn で A2A サービスを起動する。
init_telemetry を最初に呼ぶことで、MCP ツール呼び出しと LLM 呼び出しが
同一の TracerProvider でトレースされる。
"""

import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.tech_support_agent.app import create_app

if __name__ == "__main__":
    # サービス名 "tech-support-agent" は OTLP の resource.service.name 属性になる。
    # Tempo でこのサービスの KB 検索スパンや LLM スパンを絞り込む際のキー。
    init_telemetry("tech-support-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9002")))
