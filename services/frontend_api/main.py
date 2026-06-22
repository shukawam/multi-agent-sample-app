import os

import uvicorn

from services._shared.a2a_client import AgentClient
from services._shared.obs.telemetry import init_telemetry
from services.frontend_api.app import create_app

if __name__ == "__main__":
    init_telemetry("frontend-api")
    triage = AgentClient(os.environ["TRIAGE_URL"])
    uvicorn.run(create_app(triage), host="0.0.0.0", port=int(os.getenv("PORT", "9000")))
