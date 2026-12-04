import csv
import io
import json
import zipfile
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import JSON, Table, text
from sqlalchemy.orm import Session

from app.db import Base, get_db
from app.models import NON_BUSINESS_TABLES, utcnow

router = APIRouter(prefix="/export", tags=["export"])
DbSession = Annotated[Session, Depends(get_db)]


# 以 metadata 列舉業務資料表（排除認證與遷移版本）；之後新增的資料表自動納入匯出。
def _business_tables() -> list[Table]:
    return [t for t in Base.metadata.sorted_tables if t.name not in NON_BUSINESS_TABLES]


# 讀出單一資料表全部紀錄（經 ORM 型別轉換，日期與 JSON 欄位為 Python 物件）。
def _rows(db: Session, table: Table) -> list[dict]:
    order = list(table.primary_key.columns)
    return [dict(row._mapping) for row in db.execute(table.select().order_by(*order))]


# JSON 序列化無法直接處理的日期型別轉 ISO 字串。
def _json_default(value: object) -> str:
    if isinstance(value, datetime | date):
        return value.isoformat()
    raise TypeError(f"無法序列化 {type(value).__name__}")


# 下載檔名帶上匯出時間，方便辨識備份版本。
def _filename(ext: str) -> str:
    return f"hearthindex-{utcnow().strftime('%Y%m%d-%H%M%S')}.{ext}"


# JSON 全量匯出：單一檔案含匯出時間、資料庫結構版本與每個業務資料表的全部紀錄。
@router.get("/json")
def export_json(db: DbSession) -> Response:
    version = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    payload = {
        "exported_at": utcnow().isoformat(),
        "schema_version": version,
        "tables": {t.name: _rows(db, t) for t in _business_tables()},
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default)
    return Response(
        body,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{_filename("json")}"'},
    )


# CSV 匯出：每個資料表一個 UTF-8（含 BOM，Excel 可正確顯示中文）檔案，打包成 zip；JSON 欄位寫成 JSON 字串。
@router.get("/csv")
def export_csv(db: DbSession) -> Response:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for table in _business_tables():
            json_columns = {c.name for c in table.columns if isinstance(c.type, JSON)}
            text_buffer = io.StringIO()
            writer = csv.writer(text_buffer)
            columns = [c.name for c in table.columns]
            writer.writerow(columns)
            for row in _rows(db, table):
                writer.writerow(
                    [
                        json.dumps(row[c], ensure_ascii=False)
                        if c in json_columns
                        else _csv_value(row[c])
                        for c in columns
                    ]
                )
            archive.writestr(f"{table.name}.csv", text_buffer.getvalue().encode("utf-8-sig"))
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{_filename("zip")}"'},
    )


# CSV 儲存格值：None 為空字串、日期轉 ISO、布林轉 true/false。
def _csv_value(value: object) -> object:
    if value is None:
        return ""
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return value
