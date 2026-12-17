FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1
ENV PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project

COPY sample_service ./sample_service

EXPOSE 8000
CMD ["uvicorn", "sample_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
