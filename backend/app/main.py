from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from app.clock import Clock
from app.config import Settings
from app.db import make_engine
from app.errors import AppError, app_error_handler
from app.migrations import upgrade_to_head
from app.routers import (
    access,
    address_reviews,
    attachments,
    auth,
    dependencies,
    device_types,
    devices,
    discovered,
    exports,
    graphs,
    home,
    impact,
    imports,
    interfaces,
    ip_overview,
    networks,
    nginx,
    notifications,
    overview,
    reminders,
    renewals,
    scan,
    search,
    services,
    tunnels,
)
from app.runtime import Runtime
from app.services import attachments as attachment_service

# 需要登入的業務路由；新增功能時加在這裡即自動受保護。
PROTECTED_ROUTERS: list[APIRouter] = [
    device_types.router,
    devices.router,
    interfaces.router,
    networks.router,
    imports.router,
    exports.router,
    scan.router,
    search.router,
    discovered.router,
    renewals.router,
    reminders.router,
    notifications.router,
    services.router,
    dependencies.router,
    nginx.router,
    nginx.locations_router,
    tunnels.router,
    access.router,
    address_reviews.router,
    attachments.router,
    overview.router,
    ip_overview.router,
    graphs.router,
    impact.router,
    home.router,
]


# 應用工廠：每個 app 擁有自己的引擎與設定，測試可各自指向暫存資料庫；啟動時自動遷移到最新結構。
# clock 可替換為 FakeClock，讓測試控制排程與到期計算的「現在」。
def create_app(settings: Settings | None = None, clock: Clock | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_path)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    runtime = Runtime(settings, clock or Clock(), session_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        upgrade_to_head(engine)
        with session_factory() as db:
            attachment_service.cleanup_orphans(db, settings.attachments_dir)
        runtime.start()
        yield
        runtime.shutdown()
        engine.dispose()

    app = FastAPI(
        title="HearthIndex",
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.runtime = runtime
    app.add_exception_handler(AppError, app_error_handler)

    api = APIRouter(prefix="/api")
    api.add_api_route("/health", health, methods=["GET"], tags=["system"])
    api.include_router(auth.router)
    # 白名單以外的路由全部掛在 protected 底下，統一由 require_user 擋下未登入請求。
    protected = APIRouter(dependencies=[Depends(auth.require_user)])
    for router in PROTECTED_ROUTERS:
        protected.include_router(router)
    api.include_router(protected)
    app.include_router(api)

    _mount_spa(app, settings)
    return app


# 健康檢查只回報服務與資料庫是否可用，刻意不帶任何業務資料，因此不需登入。
def health(request: Request) -> dict[str, str]:
    with request.app.state.engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}


# SPA fallback：/api 以外的未知路徑回傳 index.html 交給前端路由；/api 下的未知路徑維持 404 JSON。
def _mount_spa(app: FastAPI, settings: Settings) -> None:
    static_dir = settings.static_dir.resolve()

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (static_dir / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(static_dir):
            return FileResponse(candidate)
        index = static_dir / "index.html"
        if not index.is_file():
            return JSONResponse(status_code=404, content={"detail": "前端尚未建置"})
        return FileResponse(index)
