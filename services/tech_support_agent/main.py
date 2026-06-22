import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.tech_support_agent.app import create_app

if __name__ == "__main__":
    init_telemetry("tech-support-agent")
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9002")))
