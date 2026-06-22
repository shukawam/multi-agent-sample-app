import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.returns_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("returns-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9004")))
