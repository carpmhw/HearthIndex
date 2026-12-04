from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


# 商業規則錯誤：統一輸出 {"detail": {"code", "message", "field", "conflicts"}}，前端依 code 與 field 標示欄位。
class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        field: str | None = None,
        conflicts: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.field = field
        self.conflicts = conflicts or []


# 把 AppError 轉成固定格式的 JSON 回應。
async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": {
                "code": exc.code,
                "message": exc.message,
                "field": exc.field,
                "conflicts": exc.conflicts,
            }
        },
    )


# 常用的 404 捷徑，讓各路由查不到資源時訊息一致。
def not_found(entity: str) -> AppError:
    return AppError(404, "not_found", f"找不到{entity}")
