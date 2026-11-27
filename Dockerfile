FROM python:3.14-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY app ./app

ENV UVICORN_PORT=5002

EXPOSE 5002

FROM base AS development
CMD [".venv/bin/python", "-m", "app", "--host", "0.0.0.0", "--reload"]

FROM base AS runner
RUN useradd --create-home --shell /usr/sbin/nologin appuser && chown -R appuser:appuser /app
USER appuser
CMD [".venv/bin/python", "-m", "app", "--host", "0.0.0.0"]
