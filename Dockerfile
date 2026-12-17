# syntax=docker/dockerfile:1

# 第一階段：建置前端（型別檔 src/api/schema.d.ts 已提交，不需要在這裡啟動後端產生）
FROM node:24-slim AS web
WORKDIR /web
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# 第二階段：下載 IEEE OUI 清單並轉成廠牌對照檔；下載失敗時建置中止。
FROM python:3.12-slim AS oui
COPY backend/scripts/build_oui.py /build_oui.py
RUN python /build_oui.py /oui.tsv

# 第三階段：執行環境，FastAPI 同時提供 API 與前端靜態檔
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.29 /uv /bin/uv
# 掃描工具；以檔案能力（cap_net_raw）讓非 root 服務使用者也能送 ARP 封包，不需要特權容器。
# busybox 只供 Compose 健康檢查呼叫 `busybox wget`，避免每次探測都啟動 Python；不建立全域指令連結。
RUN apt-get update \
    && apt-get install -y --no-install-recommends arp-scan nmap libcap2-bin busybox \
    && setcap cap_net_raw+eip /usr/sbin/arp-scan \
    && setcap cap_net_raw+eip /usr/bin/nmap \
    && apt-get purge -y libcap2-bin \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH" \
    HEARTHINDEX_DATABASE_PATH=/data/hearthindex.db \
    HEARTHINDEX_HOST=0.0.0.0 \
    HEARTHINDEX_PORT=8470
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/app ./app
COPY backend/alembic ./alembic
COPY backend/alembic.ini ./
COPY --from=web /web/dist ./app/static
COPY --from=oui /oui.tsv ./app/data/oui.tsv
RUN useradd --system --uid 10001 --home /data hearth && mkdir -p /data && chown hearth /data
USER hearth
VOLUME ["/data"]
# 排程器（第二期）只能有一份，因此固定單一 worker。
CMD ["sh", "-c", "exec uvicorn app.main:create_app --factory --host \"$HEARTHINDEX_HOST\" --port \"$HEARTHINDEX_PORT\" --workers 1 --proxy-headers"]
