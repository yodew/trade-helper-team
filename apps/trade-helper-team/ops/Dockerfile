FROM node:24-bookworm-slim AS frontend
WORKDIR /build/web
RUN npm install --global pnpm@11.25.0
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

FROM python:3.12-slim-bookworm AS backend
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl     && curl --fail --location --silent --show-error https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/keyrings/postgresql.asc     && echo 'deb [signed-by=/usr/share/keyrings/postgresql.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main' > /etc/apt/sources.list.d/postgresql.list     && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16     && apt-get clean && rm -rf /var/lib/apt/lists/*
WORKDIR /app/server
COPY server/pyproject.toml server/uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY server/alembic.ini ./
COPY server/migrations ./migrations
COPY server/trade_helper_team ./trade_helper_team
COPY --from=frontend /build/web/dist /app/web
ENV PATH="/app/server/.venv/bin:${PATH}" TRADE_HELPER_FRONTEND_DIR=/app/web PYTHONUNBUFFERED=1
CMD ["uvicorn", "trade_helper_team.main:app", "--host", "0.0.0.0", "--port", "8000"]
