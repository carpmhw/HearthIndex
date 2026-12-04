"""Excel 匯入：解析 xlsx、標題自動對應、值轉換與問題檢查。後端不保存暫存檔，預覽與確認各自完整驗證。"""

import io
import re
from datetime import date, datetime
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Device, DeviceType, Interface, IpAssignment
from app.services import addressing, discovery

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
IMPORT_FIELDS = ("name", "mac", "ip", "notes", "purchase_date", "purchase_source")

# 標題同義字（正規化後比對：去空白、轉小寫）。
HEADER_ALIASES = {
    "name": {"名稱", "設備名稱", "裝置名稱", "設備", "裝置", "name"},
    "mac": {"mac", "mac位址", "macaddress", "實體位址"},
    "ip": {"ip", "保留ip", "ip位址", "ipaddress", "固定ip"},
    "notes": {"備註", "說明", "note", "notes"},
    "purchase_date": {"購買日", "購買日期", "購入日", "購入日期", "購買時間"},
    "purchase_source": {"購買來源", "購買地點", "來源", "通路", "購買通路"},
}


class ParsedSheet(BaseModel):
    name: str
    default_type_id: int | None
    headers: list[str]
    mapping: list[str | None]
    rows: list[list[str]]
    row_numbers: list[int]


class ImportRow(BaseModel):
    sheet: str
    row_number: int
    type_id: int | None = None
    name: str = ""
    mac: str = ""
    ip: str = ""
    notes: str = ""
    purchase_date: str = ""
    purchase_source: str = ""


class RowIssue(BaseModel):
    code: str
    field: str
    message: str


class RowResult(BaseModel):
    sheet: str
    row_number: int
    mac: str | None
    ip: str | None
    network_id: int | None
    purchase_date: date | None
    purchase_date_precision: str
    notes: str | None
    issues: list[RowIssue]


# 正規化標題文字以便比對同義字。
def _normalize_header(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


# 依標題文字猜對應欄位；同一欄位只對應第一個符合的標題。
def guess_mapping(headers: list[str]) -> list[str | None]:
    mapping: list[str | None] = []
    used: set[str] = set()
    for header in headers:
        normalized = _normalize_header(header)
        field = next(
            (f for f, aliases in HEADER_ALIASES.items() if normalized in aliases and f not in used),
            None,
        )
        if field:
            used.add(field)
        mapping.append(field)
    return mapping


# 儲存格值轉成字串；Excel 日期儲存格轉為 YYYY-MM-DD，整數型浮點去掉小數點。
def _cell_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


# 解析上傳的 xlsx：每個工作表第一列為標題，略過全空白列；分頁名稱與類型名稱相同時預設為該類型。
def parse_workbook(db: Session, content: bytes) -> list[ParsedSheet]:
    if len(content) > MAX_UPLOAD_BYTES:
        raise AppError(413, "file_too_large", "檔案超過 10 MB")
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    # 不可信上傳檔的解析邊界：非 zip、缺少必要部件或內容損毀時 openpyxl 會拋出這幾類例外。
    except (BadZipFile, InvalidFileException, KeyError, OSError, ValueError):
        raise AppError(422, "invalid_workbook", "無法讀取檔案，只支援 .xlsx 格式") from None
    types_by_name = {t.name: t.id for t in db.scalars(select(DeviceType))}
    sheets = []
    for worksheet in workbook.worksheets:
        values = list(worksheet.iter_rows(values_only=True))
        if not values:
            continue
        headers = [_cell_text(v) for v in values[0]]
        rows, numbers = [], []
        for offset, raw in enumerate(values[1:], start=2):
            cells = [_cell_text(v) for v in raw]
            if any(cells):
                cells += [""] * (len(headers) - len(cells))
                rows.append(cells[: len(headers)])
                numbers.append(offset)
        sheets.append(
            ParsedSheet(
                name=worksheet.title,
                default_type_id=types_by_name.get(worksheet.title.strip()),
                headers=headers,
                mapping=guess_mapping(headers),
                rows=rows,
                row_numbers=numbers,
            )
        )
    workbook.close()
    return sheets


_DAY = re.compile(r"^(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})日?$")
_MONTH = re.compile(r"^(\d{4})[-/.年](\d{1,2})月?$")
_YEAR = re.compile(r"^(\d{4})年?$")


# 依內容判定購買日精確度：完整日期→日、年月→月、只有年→年；無法辨識回傳 (None, "unknown")。
def parse_purchase_date(raw: str) -> tuple[date | None, str]:
    text = raw.strip()
    try:
        if match := _DAY.match(text):
            return date(int(match[1]), int(match[2]), int(match[3])), "day"
        if match := _MONTH.match(text):
            return date(int(match[1]), int(match[2]), 1), "month"
        if match := _YEAR.match(text):
            return date(int(match[1]), 1, 1), "year"
    except ValueError:
        pass
    return None, "unknown"


# 檢查每一列並算出轉換結果；同時比對系統既有資料與檔案內重複。所有列一起檢查才能發現檔案內重複。
def validate_rows(db: Session, rows: list[ImportRow]) -> list[RowResult]:
    type_ids = set(db.scalars(select(DeviceType.id)))
    results = []
    mac_seen: dict[str, str] = {}
    ip_seen: dict[tuple[int, int], str] = {}
    for row in rows:
        issues: list[RowIssue] = []
        where = f"「{row.sheet}」第 {row.row_number} 列"
        if not row.name.strip():
            issues.append(RowIssue(code="missing_name", field="name", message="缺少設備名稱"))
        if row.type_id is None or row.type_id not in type_ids:
            issues.append(RowIssue(code="missing_type", field="type_id", message="需指定類型"))

        mac = None
        if row.mac.strip():
            try:
                mac = addressing.normalize_mac(row.mac)
            except AppError as exc:
                issues.append(RowIssue(code=exc.code, field="mac", message=exc.message))
        if mac:
            if conflict := addressing.mac_conflict(db, mac):
                issues.append(
                    RowIssue(
                        code="mac_exists",
                        field="mac",
                        message=f"MAC 已存在：{conflict['device_name']}",
                    )
                )
            if mac in mac_seen:
                issues.append(
                    RowIssue(
                        code="mac_duplicate_in_file",
                        field="mac",
                        message=f"MAC 與{mac_seen[mac]}重複",
                    )
                )
            mac_seen.setdefault(mac, where)

        ip, network_id = None, None
        if row.ip.strip():
            try:
                parsed = addressing.parse_ip(row.ip)
            except AppError as exc:
                issues.append(RowIssue(code=exc.code, field="ip", message=exc.message))
            else:
                ip = str(parsed)
                network = addressing.find_network_for_ip(db, parsed)
                if network is None:
                    issues.append(
                        RowIssue(code="ip_outside_network", field="ip", message="IP 不在任何網段")
                    )
                else:
                    network_id = network.id
                    key = (network.id, int(parsed))
                    if conflict := addressing.ip_conflict(db, network.id, int(parsed)):
                        issues.append(
                            RowIssue(
                                code="ip_exists",
                                field="ip",
                                message=f"IP 已存在：{conflict['device_name']}",
                            )
                        )
                    if key in ip_seen:
                        issues.append(
                            RowIssue(
                                code="ip_duplicate_in_file",
                                field="ip",
                                message=f"IP 與{ip_seen[key]}重複",
                            )
                        )
                    ip_seen.setdefault(key, where)

        purchase_date, precision = parse_purchase_date(row.purchase_date)
        notes = row.notes.strip()
        if row.purchase_date.strip() and precision == "unknown":
            original = f"購買日原文：{row.purchase_date.strip()}"
            notes = f"{notes}\n{original}" if notes else original

        results.append(
            RowResult(
                sheet=row.sheet,
                row_number=row.row_number,
                mac=mac,
                ip=ip,
                network_id=network_id,
                purchase_date=purchase_date,
                purchase_date_precision=precision,
                notes=notes or None,
                issues=issues,
            )
        )
    return results


# 確認匯入：重新驗證，任何一列有問題就整批拒絕（409），否則在同一交易寫入；匯入資料一律標為「推估」。
def commit_rows(db: Session, rows: list[ImportRow]) -> int:
    results = validate_rows(db, rows)
    problems = [r for r in results if r.issues]
    if problems:
        raise AppError(
            409,
            "import_conflict",
            "資料已變動或仍有問題，請重新預覽",
            conflicts=[
                {
                    "sheet": r.sheet,
                    "row_number": r.row_number,
                    "issues": [i.message for i in r.issues],
                }
                for r in problems
            ],
        )
    for row, result in zip(rows, results, strict=True):
        device = Device(
            name=row.name.strip(),
            type_id=row.type_id,
            notes=result.notes,
            purchase_date=result.purchase_date,
            purchase_date_precision=result.purchase_date_precision,
            purchase_source=row.purchase_source.strip() or None,
            confidence="estimated",
            attributes={},
        )
        db.add(device)
        if result.mac or result.ip:
            interface = Interface(mac=result.mac)
            device.interfaces.append(interface)
            if result.ip:
                ip_int = int(addressing.parse_ip(result.ip))
                interface.ip_assignments.append(
                    IpAssignment(
                        network_id=result.network_id,
                        ip=result.ip,
                        ip_int=ip_int,
                        kind="dhcp_reservation",
                    )
                )
    db.flush()
    for row_result in results:
        if row_result.mac:
            interface = db.scalar(select(Interface).where(Interface.mac == row_result.mac))
            discovery.mark_bound(db, row_result.mac, interface.id)
    db.commit()
    return len(rows)
