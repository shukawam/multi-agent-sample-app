"""triage エージェントのエントリポイント。

OTel を初期化してから uvicorn で A2A サービスを起動する。
init_telemetry を最初に呼ぶことで、LLM 呼び出しと A2A 呼び出しの両方が
同一の TracerProvider でトレースされる。
"""

import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.triage_agent.app import create_app

if __name__ == "__main__":
    # サービス名 "triage-agent" は OTLP の resource.service.name 属性になる。
    # Tempo でこのサービスのスパンを識別するキーとして使われる。
    init_telemetry("triage-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9001")))
