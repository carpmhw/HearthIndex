"""設備的商業規則：類型屬性驗證、購買日精確度、父子關係檢查、刪除參照、待補資料判定與複製網卡結構。"""

import re
from collections.abc import Callable
from datetime import date
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    Device,
    DeviceType,
    Interface,
    NginxSite,
    Renewal,
    Service,
    Tunnel,
    TunnelConnector,
)

if TYPE_CHECKING:
    from app.schemas import DeviceIn

INACTIVE_STATUSES = {"retired", "transferred"}


# 依類型「目前」的欄位定義驗證屬性；不在定義內的鍵原樣保留不驗證（欄位被移除後舊值仍可檢視）。
def validate_attributes(device_type: DeviceType, attributes: dict) -> dict:
    cleaned = dict(attributes)
    for definition in device_type.field_definitions:
        key = definition["key"]
        field = f"attributes.{key}"
        value = cleaned.get(key)
        if value is None or value == "":
            cleaned.pop(key, None)
            if definition.get("required"):
                raise AppError(
                    422, "attribute_required", f"{definition['label']}為必填", field=field
                )
            continue
        kind = definition["type"]
        valid = (
            (kind == "text" and isinstance(value, str))
            or (kind == "number" and isinstance(value, int | float) and not isinstance(value, bool))
            or (kind == "boolean" and isinstance(value, bool))
            or (kind == "select" and value in definition.get("options", []))
            or (kind == "date" and isinstance(value, str) and _is_iso_date(value))
        )
        if not valid:
            raise AppError(
                422, "invalid_attribute", f"{definition['label']}的值不符合欄位型別", field=field
            )
    return cleaned


# 檢查是否為 YYYY-MM-DD 格式的合法日期。
def _is_iso_date(value: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


# 購買日依精確度存成該期間第一天；精確度不詳時不保存日期，以免顯示出不存在的精度。
def normalize_purchase_date(value: date | None, precision: str) -> date | None:
    if precision == "unknown":
        return None
    if value is None:
        raise AppError(
            422, "purchase_date_required", "請填寫購買日或將精確度設為不詳", field="purchase_date"
        )
    if precision == "month":
        return value.replace(day=1)
    if precision == "year":
        return value.replace(month=1, day=1)
    return value


# 檢查安裝於／供電來源：目標須存在、不可指向自己，且安裝於不能形成循環；
# 供電設備只在供電方式為 UPS 時有意義（市電、電池不建檔）。不限制目標的類型，表單篩選只是輸入輔助。
# 非實體設備的供電跟隨宿主，不能有自己的供電方式或供電設備；回 422 而不是改寫，避免 API 送出的值被默默吞掉。
def validate_relations(
    db: Session,
    device_id: int | None,
    is_physical: bool,
    installed_in_id: int | None,
    power_supply: str,
    power_source_id: int | None,
) -> None:
    if not is_physical and (power_supply != "unknown" or power_source_id is not None):
        raise AppError(
            422,
            "virtual_device_power",
            "非實體設備的供電跟隨宿主，不需設定供電方式或供電設備",
            field="power_supply",
        )
    for field, target_id in (
        ("installed_in_id", installed_in_id),
        ("power_source_id", power_source_id),
    ):
        if target_id is None:
            continue
        if target_id == device_id:
            raise AppError(422, "self_reference", "不能指向設備本身", field=field)
        if db.get(Device, target_id) is None:
            raise AppError(422, "invalid_reference", "指定的設備不存在", field=field)
    if power_source_id is not None and power_supply != "ups":
        raise AppError(
            422,
            "power_source_requires_ups",
            "供電方式為 UPS 時才能指定供電設備",
            field="power_source_id",
        )
    if device_id is None or installed_in_id is None:
        return
    # 從新的上層往上走，若會走回自己就是循環；visited 防止既有資料異常時無限迴圈。
    current = db.get(Device, installed_in_id)
    visited: set[int] = set()
    while current is not None and current.id not in visited:
        if current.id == device_id:
            raise AppError(
                422, "installation_cycle", "此設定會讓「安裝於」形成循環", field="installed_in_id"
            )
        visited.add(current.id)
        current = db.get(Device, current.installed_in_id) if current.installed_in_id else None


# 刪除設備前要檢查的參照來源；之後各期新增指向設備的資料表，在此註冊即可納入刪除檢查。
ReferenceFinder = Callable[[Session, int], list[dict]]
DEVICE_REFERENCE_FINDERS: list[ReferenceFinder] = []


# 註冊一個參照查詢函數（裝飾器形式）。
def device_reference(finder: ReferenceFinder) -> ReferenceFinder:
    DEVICE_REFERENCE_FINDERS.append(finder)
    return finder


# 被其他設備設為「安裝於」。
@device_reference
def _installed_children(db: Session, device_id: int) -> list[dict]:
    rows = db.scalars(select(Device).where(Device.installed_in_id == device_id))
    return [{"kind": "安裝於此", "id": d.id, "name": d.name} for d in rows]


# 被其他設備設為「供電來源」。
@device_reference
def _powered_devices(db: Session, device_id: int) -> list[dict]:
    rows = db.scalars(select(Device).where(Device.power_source_id == device_id))
    return [{"kind": "供電來源", "id": d.id, "name": d.name} for d in rows]


# 被其他設備的網卡設為「連接到」（自己的網卡不算，會隨設備一併刪除）。
@device_reference
def _connected_interfaces(db: Session, device_id: int) -> list[dict]:
    rows = db.scalars(
        select(Interface).where(
            Interface.connected_to_id == device_id, Interface.device_id != device_id
        )
    )
    return [{"kind": "連接到", "id": i.device_id, "name": i.device.name} for i in rows]


# 被到期項目設為關聯設備（第二期）。
@device_reference
def _renewals(db: Session, device_id: int) -> list[dict]:
    rows = db.scalars(select(Renewal).where(Renewal.device_id == device_id))
    return [{"kind": "到期項目", "id": r.id, "name": r.name} for r in rows]


# 第三期：作為服務、Nginx 站台的執行主機，或部署了 Tunnel Connector。
@device_reference
def _hosted_records(db: Session, device_id: int) -> list[dict]:
    refs = [
        {"kind": "服務執行主機", "id": s.id, "name": s.name}
        for s in db.scalars(select(Service).where(Service.host_device_id == device_id))
    ]
    refs += [
        {"kind": "Nginx 站台主機", "id": n.id, "name": n.server_name}
        for n in db.scalars(select(NginxSite).where(NginxSite.host_device_id == device_id))
    ]
    # 同一通道在此設備有多筆部署時只列一次
    refs += [
        {"kind": "Tunnel Connector", "id": t.id, "name": t.name}
        for t in db.scalars(
            select(Tunnel)
            .join(TunnelConnector)
            .where(TunnelConnector.device_id == device_id)
            .distinct()
            .order_by(Tunnel.name)
        )
    ]
    return refs


# 刪除設備：仍被參照時 409 並列出參照者；否則連同網卡與 IP 配置一併刪除。
def delete_device(db: Session, device: Device) -> None:
    conflicts = [ref for finder in DEVICE_REFERENCE_FINDERS for ref in finder(db, device.id)]
    if conflicts:
        names = "、".join(f"{c['name']}（{c['kind']}）" for c in conflicts)
        raise AppError(409, "device_referenced", f"仍被其他紀錄參照：{names}", conflicts=conflicts)
    db.delete(device)


# 必須在日期正規化前檢查，避免「不詳」清掉實值而掩蓋矛盾的輸入。
def validate_unavailable_data(body: "DeviceIn") -> None:
    if body.serial_number_reason and body.serial_number:
        raise AppError(
            422, "serial_number_conflict", "已填序號，請取消缺值原因", field="serial_number_reason"
        )
    if body.purchase_date_unavailable and (
        body.purchase_date is not None or body.purchase_date_precision != "unknown"
    ):
        raise AppError(
            422,
            "purchase_date_conflict",
            "已有購買日期或精確度，請取消無法確認",
            field="purchase_date_unavailable",
        )


# 缺值原因只排除對應欄位，不能代替整台設備的資料核實。
def missing_items(device: Device) -> list[str]:
    if device.status in INACTIVE_STATUSES:
        return []
    missing = []
    if device.confidence in ("estimated", "unknown"):
        missing.append("confidence")
    if device.type.is_physical:
        if not device.serial_number and not device.serial_number_reason:
            missing.append("serial_number")
        if device.purchase_date_precision == "unknown" and not device.purchase_date_unavailable:
            missing.append("purchase_date")
    return missing


_COMPACT = re.compile(r"[\s:\-.]")


# 關鍵字比對：名稱、型號、序號、備註、IP 不分大小寫；MAC 去除分隔符號後比對片段。
def matches_keyword(device: Device, keyword: str) -> bool:
    needle = keyword.strip().lower()
    if not needle:
        return True
    texts = [device.name, device.model, device.serial_number, device.notes]
    texts += [a.ip for i in device.interfaces for a in i.ip_assignments]
    if any(t and needle in t.lower() for t in texts):
        return True
    compact = _COMPACT.sub("", needle).upper()
    return bool(compact) and any(
        i.mac and compact in i.mac.replace(":", "") for i in device.interfaces
    )


# 複製設備時的網卡結構：依來源網卡順序建立全新的網卡，只沿用名稱標籤與連線方式。
# MAC、IP 配置、接線、連接埠、備註與掃描紀錄都是個別設備的網路身分，刻意不帶，也不需要走掃描綁定。
def interface_structure(source: Device) -> list[Interface]:
    return [Interface(label=i.label, connection_type=i.connection_type) for i in source.interfaces]
