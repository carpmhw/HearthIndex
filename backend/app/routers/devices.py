from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db, get_or_404
from app.errors import AppError, not_found
from app.models import (
    Attachment,
    Device,
    DeviceType,
    Interface,
    IpAssignment,
    Network,
    NetworkZone,
    Renewal,
)
from app.schemas import (
    BatchApplied,
    BatchApplyTarget,
    BatchRow,
    BatchTarget,
    DeviceChild,
    DeviceDetailOut,
    DeviceIn,
    DeviceOut,
    DeviceRef,
    DeviceStatus,
    InheritedPower,
    LocationBatch,
    Ref,
    RenewalRef,
    StatusBatch,
    UpsBatch,
    device_fields,
    device_icon,
)
from app.services import attachments as attachment_service
from app.services import device_batch, scanning
from app.services import devices as device_service

router = APIRouter(prefix="/devices", tags=["devices"])
DbSession = Annotated[Session, Depends(get_db)]

# 預載設備清單會用到的所有關聯，避免逐筆延遲載入。
DEVICE_LOAD = (
    selectinload(Device.type).selectinload(DeviceType.category),
    selectinload(Device.interfaces)
    .selectinload(Interface.ip_assignments)
    .selectinload(IpAssignment.network)
    .selectinload(Network.zones)
    .selectinload(NetworkZone.device_types),
)


class PendingDevice(BaseModel):
    id: int
    name: str
    type_name: str
    confidence: str
    missing: list[str]


# 以 id 載入單一設備（含所有關聯），不存在時 404。
def load_device(db: Session, device_id: int) -> Device:
    device = db.scalar(select(Device).options(*DEVICE_LOAD).where(Device.id == device_id))
    if device is None:
        raise not_found("設備")
    return device


# 非實體設備的供電跟隨宿主：取由近到遠第一台實體上層設備的供電；
# 上層全是非實體（例如 VPS 安裝於雲端廠商）時由最上層提供；沒有安裝於時無從推導。
def _inherited_power(db: Session, ancestors: list[Device]) -> InheritedPower:
    if not ancestors:
        return InheritedPower(kind="none", host=None, power_supply=None, power_source=None)
    host = next((a for a in ancestors if a.type.is_physical), None)
    if host is None:
        top = ancestors[-1]
        return InheritedPower(
            kind="provider",
            host=Ref(id=top.id, name=top.name),
            power_supply=None,
            power_source=None,
        )
    source = db.get(Device, host.power_source_id) if host.power_source_id else None
    return InheritedPower(
        kind="host",
        host=Ref(id=host.id, name=host.name),
        power_supply=host.power_supply,
        power_source=Ref(id=source.id, name=source.name) if source else None,
    )


# 單筆設備詳細輸出：額外帶上「安裝於」上層鏈、子設備、接在此 UPS 上的設備，以及非實體設備推導出的供電。
def device_detail(db: Session, device: Device) -> DeviceDetailOut:
    # 由近到遠的上層設備；seen 防止既有資料異常時無限迴圈
    ancestors: list[Device] = []
    parent_id = device.installed_in_id
    seen: set[int] = set()
    while parent_id and parent_id not in seen:
        parent = db.get(Device, parent_id)
        seen.add(parent_id)
        ancestors.append(parent)
        parent_id = parent.installed_in_id
    chain = [Ref(id=a.id, name=a.name) for a in reversed(ancestors)]
    children = db.scalars(
        select(Device).where(Device.installed_in_id == device.id).order_by(Device.name)
    ).all()
    powered = db.scalars(
        select(Device).where(Device.power_source_id == device.id).order_by(Device.name)
    ).all()
    return DeviceDetailOut(
        **device_fields(device, lambda i: db.get(Device, i), scanning.get_settings(db).cidrs),
        parent_chain=chain,
        inherited_power=None if device.type.is_physical else _inherited_power(db, ancestors),
        children=[
            DeviceChild(
                id=c.id,
                name=c.name,
                icon=device_icon(c),
                type_name=c.type.name,
                attributes=c.attributes,
            )
            for c in children
        ],
        powered_devices=[DeviceRef(id=p.id, name=p.name, icon=device_icon(p)) for p in powered],
        renewals=[
            RenewalRef(id=r.id, name=r.name, kind=r.kind, due_date=r.due_date)
            for r in db.scalars(
                select(Renewal).where(Renewal.device_id == device.id).order_by(Renewal.due_date)
            )
        ],
    )


# 新增與修改共用的欄位寫入：驗證類型、屬性、購買日精確度與父子關係後才寫入；待確認設備登記也使用。
def apply_device_input(db: Session, device: Device, body: DeviceIn) -> None:
    device_type = db.get(DeviceType, body.type_id)
    if device_type is None:
        raise AppError(422, "invalid_type", "類型不存在", field="type_id")
    device_service.validate_relations(
        db,
        device.id,
        device_type.is_physical,
        body.installed_in_id,
        body.power_supply,
        body.power_source_id,
    )
    device_service.validate_unavailable_data(body)
    data = body.model_dump()
    # 輸入欄位叫 icon_override 以區分「實際顯示的 icon」，存入模型的 icon 欄
    data["icon"] = data.pop("icon_override")
    data["attributes"] = device_service.validate_attributes(device_type, body.attributes)
    data["purchase_date"] = device_service.normalize_purchase_date(
        body.purchase_date, body.purchase_date_precision
    )
    for key, value in data.items():
        setattr(device, key, value)


# 設備清單：關鍵字（含 MAC 片段與 IP）與類別、類型、狀態、位置篩選；已淘汰／已轉出預設不列出。
@router.get("", response_model=list[DeviceOut])
def list_devices(
    db: DbSession,
    q: str = "",
    category_id: int | None = None,
    type_id: int | None = None,
    status: Annotated[list[DeviceStatus] | None, Query()] = None,
    location: str | None = None,
    include_inactive: bool = False,
) -> list[DeviceOut]:
    devices = db.scalars(select(Device).options(*DEVICE_LOAD).order_by(Device.name)).all()
    by_id = {d.id: d for d in devices}
    cidrs = scanning.get_settings(db).cidrs
    result = []
    for device in devices:
        if status:
            if device.status not in status:
                continue
        elif not include_inactive and device.status in device_service.INACTIVE_STATUSES:
            continue
        if category_id is not None and device.type.category_id != category_id:
            continue
        if type_id is not None and device.type_id != type_id:
            continue
        if location and device.location != location:
            continue
        if not device_service.matches_keyword(device, q):
            continue
        result.append(DeviceOut(**device_fields(device, by_id.get, cidrs)))
    return result


# 位置下拉選單的候選值。
@router.get("/locations", response_model=list[str])
def list_locations(db: DbSession) -> list[str]:
    rows = db.scalars(
        select(Device.location)
        .where(Device.location.is_not(None))
        .distinct()
        .order_by(Device.location)
    )
    return list(rows)


# 待補資料清單：首頁區塊與完整清單共用。
@router.get("/pending", response_model=list[PendingDevice])
def pending_devices(db: DbSession) -> list[PendingDevice]:
    devices = db.scalars(select(Device).options(*DEVICE_LOAD).order_by(Device.name)).all()
    return [
        PendingDevice(
            id=d.id, name=d.name, type_name=d.type.name, confidence=d.confidence, missing=missing
        )
        for d in devices
        if (missing := device_service.missing_items(d))
    ]


# 批次操作預覽：逐台回傳原值、新值與不可修改原因，不寫入任何資料。
@router.post("/batch/preview", response_model=list[BatchRow])
def preview_batch(
    body: Annotated[
        LocationBatch[BatchTarget] | UpsBatch[BatchTarget] | StatusBatch[BatchTarget],
        Body(discriminator="operation"),
    ],
    db: DbSession,
) -> list[BatchRow]:
    return device_batch.evaluate(db, device_batch.load_targets(db, body.targets), body)


# 套用批次操作：只改指定欄位，任何一台失效就整批拒絕。
@router.post("/batch/apply", response_model=BatchApplied)
def apply_batch(
    body: Annotated[
        LocationBatch[BatchApplyTarget]
        | UpsBatch[BatchApplyTarget]
        | StatusBatch[BatchApplyTarget],
        Body(discriminator="operation"),
    ],
    db: DbSession,
) -> BatchApplied:
    return BatchApplied(updated=device_batch.apply(db, body))


@router.get("/{device_id}", response_model=DeviceDetailOut)
def get_device(device_id: int, db: DbSession) -> DeviceDetailOut:
    return device_detail(db, load_device(db, device_id))


@router.post("", response_model=DeviceDetailOut, status_code=201)
def create_device(body: DeviceIn, db: DbSession) -> DeviceDetailOut:
    device = Device()
    apply_device_input(db, device, body)
    db.add(device)
    db.commit()
    return device_detail(db, load_device(db, device.id))


# 以既有設備為來源新增一台：本文是使用者確認過的完整欄位，沿用一般新增的驗證；
# 勾選 copy_interfaces 時一併建立網卡結構。設備與網卡只提交一次，任一寫入失敗全部撤銷，來源不受影響。
@router.post("/{device_id}/duplicate", response_model=DeviceDetailOut, status_code=201)
def duplicate_device(
    device_id: int,
    body: DeviceIn,
    db: DbSession,
    copy_interfaces: bool = False,
    source_created_at: datetime | None = None,
) -> DeviceDetailOut:
    source = load_device(db, device_id)
    # SQLite 可能重用已刪除的 ID。比對開表時的建立時間，仍允許同一台設備更新網卡。
    if source_created_at is not None and source.created_at != source_created_at:
        raise not_found("設備")
    device = Device()
    apply_device_input(db, device, body)
    if copy_interfaces:
        device.interfaces = device_service.interface_structure(source)
    db.add(device)
    db.commit()
    return device_detail(db, load_device(db, device.id))


@router.put("/{device_id}", response_model=DeviceDetailOut)
def update_device(device_id: int, body: DeviceIn, db: DbSession) -> DeviceDetailOut:
    device = get_or_404(db, Device, device_id, "設備")
    apply_device_input(db, device, body)
    db.commit()
    db.expire_all()
    return device_detail(db, load_device(db, device_id))


# 刪除設備：被參照時 409，否則連同網卡、IP 配置與附件刪除。
# 附件紀錄由資料庫串聯刪除，實體檔案在交易提交後才刪；刪檔失敗留下的孤兒檔由啟動時清理。
@router.delete("/{device_id}", status_code=204)
def delete_device(device_id: int, request: Request, db: DbSession) -> None:
    device = get_or_404(db, Device, device_id, "設備")
    stored = list(
        db.scalars(select(Attachment.stored_name).where(Attachment.device_id == device_id))
    )
    device_service.delete_device(db, device)
    db.commit()
    attachment_service.remove_files(request.app.state.settings.attachments_dir, stored)
