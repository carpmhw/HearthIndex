from typing import Annotated

from fastapi import APIRouter, Depends, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.services import excel_import
from app.services.excel_import import ImportRow, ParsedSheet, RowResult

router = APIRouter(prefix="/import/excel", tags=["import"])
DbSession = Annotated[Session, Depends(get_db)]


class RowsIn(BaseModel):
    rows: list[ImportRow]


class CommitResult(BaseModel):
    imported: int


# 上傳並解析 xlsx：回傳各分頁的標題、預設欄位對應、預設類型與原始儲存格；不寫入任何資料。
@router.post("/parse", response_model=list[ParsedSheet])
def parse(file: UploadFile, db: DbSession) -> list[ParsedSheet]:
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise AppError(422, "invalid_workbook", "只支援 .xlsx 格式")
    content = file.file.read(excel_import.MAX_UPLOAD_BYTES + 1)
    return excel_import.parse_workbook(db, content)


# 預覽：依前端套用欄位對應後的列資料，回傳轉換結果與問題。
@router.post("/preview", response_model=list[RowResult])
def preview(body: RowsIn, db: DbSession) -> list[RowResult]:
    return excel_import.validate_rows(db, body.rows)


# 確認匯入：重新驗證並在單一交易寫入；有任何問題整批不寫入。
@router.post("/commit", response_model=CommitResult)
def commit(body: RowsIn, db: DbSession) -> CommitResult:
    return CommitResult(imported=excel_import.commit_rows(db, body.rows))
