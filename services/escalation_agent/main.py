"""escalation-agent エントリポイント。

`python -m services.escalation_agent.main` または Docker CMD で起動する。
OTel の初期化を uvicorn 起動より先に実行することで、
LLM 呼び出し・MCP 呼び出しの両方がトレースに記録される。

escalation-agent は triage から直接、または returns-agent 経由で A2A 委譲を受ける。
後者のケースでは triage → returns → escalation の 3 階層トレースが生まれ、
このサービスが最下層のスパンを生成する。
"""

import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.escalation_agent.app import create_app

if __name__ == "__main__":
    # "escalation-agent" をサービス名として OTel リソース属性に設定する。
    # Langfuse でも同名でトレースが記録され、人間引き継ぎフローの
    # LLM 呼び出しを独立して分析できる。
    init_telemetry("escalation-agent")

    # PORT 環境変数でポートを変更可能（デフォルト 9005）。
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9005")))
