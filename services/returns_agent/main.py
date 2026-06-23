"""returns-agent エントリポイント。

`python -m services.returns_agent.main` または Docker CMD で起動する。
OTel の初期化（TracerProvider / MeterProvider の設定と OTLP エクスポータの登録）を
uvicorn 起動より先に実行することで、サービス全体の計装が有効になる。

このサービスは triage → returns → escalation という 3 階層のトレースの
中間に位置する。OTel 初期化が正しく行われることで
returns-agent が起点・中継の両方としてトレースに現れる。
"""

import os

import uvicorn

from services._shared.obs.telemetry import init_telemetry
from services.returns_agent.app import create_app

if __name__ == "__main__":
    # "returns-agent" をサービス名として OTel リソース属性に設定する。
    # Tempo で `service.name = returns-agent` でフィルタすると
    # このサービスが処理したスパンだけを確認できる。
    init_telemetry("returns-agent")

    # PORT 環境変数でポートを変更可能（デフォルト 9004）。
    uvicorn.run(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "9004")))
