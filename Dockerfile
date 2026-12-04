# syntax=docker/dockerfile:1

# 第一階段：建置前端（型別檔 src/api/schema.d.ts 已提交，不需要在這裡啟動後端產生）
FROM node:24-slim AS web
WORKDIR /web
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# 第二階段：執行環境，FastAPI 同時提供 API 與前端靜態檔
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.29 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    HEARTHINDEX_DATABASE_PATH=/data/hearthindex.db \
    HEARTHINDEX_HOST=0.0.0.0 \
    HEARTHINDEX_PORT=8000
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY --from=web /web/dist ./app/static
RUN useradd --system --uid 10001 --home /data hearth && mkdir -p /data && chown hearth /data
USER hearth
VOLUME ["/data"]
# 排程器（第二期）只能有一份，因此固定單一 worker。
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host \"$HEARTHINDEX_HOST\" --port \"$HEARTHINDEX_PORT\" --workers 1 --proxy-headers"]
