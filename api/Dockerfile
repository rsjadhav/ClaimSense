FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY api ./api
COPY data ./data

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app
COPY --from=builder /app /app
ENV PATH=/app/.venv/bin:$PATH DATA_DIR=/app/data
EXPOSE 8000
CMD ["uvicorn","api.app.main:app","--host","0.0.0.0","--port","8000"]
