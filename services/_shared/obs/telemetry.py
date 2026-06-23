"""OTel SDK の初期化・トレーサ／メータの取得ユーティリティ。

このモジュールは各サービスのエントリポイントで `init_telemetry(service_name)` を
1 度呼び出すだけで OTel の全パイプラインを起動する設計。
- TracerProvider: スパンを OTLP/HTTP 経由で OTel Collector → Tempo / Langfuse に送信。
- MeterProvider: メトリクスを OTLP/HTTP 経由で OTel Collector → Prometheus に送信。
- HTTPX の自動計装: httpx を使う A2A / MCP 呼び出しに W3C traceparent を自動注入し、
  分散トレースを 1 トレースに繋げる。

注意: Langfuse の OTLP エンドポイントは HTTP のみ（gRPC 非対応）。
そのため exporter は OTLP/HTTP を選ぶ必要がある。
"""

import os

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

# 多重初期化を防ぐフラグ。ASGI サーバが worker を複数立てる場合でも
# OTel プロバイダの登録は1回だけにする。
_initialized = False


def init_telemetry(service_name: str) -> None:
    """TracerProvider と MeterProvider を初期化し、グローバルに登録する。

    この関数はプロセス起動時に 1 度だけ呼ぶ。2 度目以降は何もしない。

    Args:
        service_name: service.name リソース属性の値（例: "triage-agent"）。
            Grafana / Langfuse のフィルタで使うサービス識別子になる。
    """
    global _initialized
    if _initialized:
        return

    # OTLP コレクタのエンドポイント。デフォルトはローカル OTel Collector の HTTP ポート。
    # Docker Compose 環境では OTEL_EXPORTER_OTLP_ENDPOINT を otel-collector のホスト名に設定する。
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")

    # ─── TracerProvider ────────────────────────────────────────────────────
    # Resource はスパンに付与されるサービス識別情報。全スパンに service.name が付く。
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    # BatchSpanProcessor: スパンをバッファに溜めてまとめて送信する（同期送信より高効率）。
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces"))
    )
    trace.set_tracer_provider(provider)

    # HTTPX の全リクエストに W3C traceparent ヘッダを自動注入する。
    # これにより A2A / MCP の HTTP 呼び出し先でトレースコンテキストが継続し、
    # frontend → triage → 専門エージェント → MCP → LLM が 1 トレースに繋がる。
    HTTPXClientInstrumentor().instrument()

    # ─── MeterProvider ─────────────────────────────────────────────────────
    # PeriodicExportingMetricReader: 一定周期でメトリクスをエクスポートする。
    # デフォルト周期は 60 秒（OTEL_METRIC_EXPORT_INTERVAL で変更可）。
    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics"))
    metrics.set_meter_provider(
        MeterProvider(resource=Resource.create({"service.name": service_name}),
                      metric_readers=[metric_reader]))

    _initialized = True


def get_tracer(name: str) -> trace.Tracer:
    """グローバル TracerProvider から Tracer を取得する。

    Args:
        name: 計装スコープ名（例: "llm", "mcp-client"）。スパンのスコープ情報として記録される。
    """
    return trace.get_tracer(name)


def get_meter(name: str):
    """グローバル MeterProvider から Meter を取得する。

    Args:
        name: 計装スコープ名（例: "llm"）。メトリクスのスコープ情報として記録される。
    """
    return metrics.get_meter(name)


def capture_content_enabled() -> bool:
    """LLM メッセージ内容のキャプチャが有効かどうかを返す。

    プロンプトや応答には個人情報・機密情報が含まれる可能性があるため、
    既定では OFF にして、環境変数で明示的に opt-in する設計。
    有効化するには: OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=true
    """
    return os.getenv("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "").lower() == "true"
