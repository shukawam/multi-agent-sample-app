FROM python:3.12-slim
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml ./
COPY uv.lock ./
COPY services ./services
COPY mcp_servers ./mcp_servers
RUN uv sync --frozen --no-dev
ENV OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
# command supplied per-service in compose
