from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import Device, Interface
from app.schemas import InterfaceIn, InterfaceOut, interface_out
from app.services import addressing, discovery, scanning

router = APIRouter(tags=["interfaces"])
DbSession = Annotated[Session, Depends(get_db)]


class MacCheck(BaseModel):
    normalized: str | None
    valid: bool
    is_private: bool
    conflict: dict | None


# 寫入網卡欄位：MAC 正規化與唯一性、「連接到」不可是自己所屬的設備。
def _apply(db: Session, interface: Interface, device_id: int, body: InterfaceIn) -> None:
    data = body.model_dump()
    if body.mac is not None:
        data["mac"] = addressing.normalize_mac(body.mac)
        addressing.ensure_mac_available(db, data["mac"], interface.id)
    if body.connected_to_id is not None:
        if body.connected_to_id == device_id:
            raise AppError(
                422, "self_connection", "不能連接到所屬設備本身", field="connected_to_id"
            )
        if db.get(Device, body.connected_to_id) is None:
            raise AppError(422, "invalid_reference", "指定的設備不存在", field="connected_to_id")
    for key, value in data.items():
        setattr(interface, key, value)


# 回傳網卡輸出（含連接到的設備名稱）。
def _out(db: Session, interface: Interface) -> InterfaceOut:
    connected = db.get(Device, interface.connected_to_id) if interface.connected_to_id else None
    return interface_out(interface, connected, scanning.get_settings(db).cidrs)


# 前端輸入 MAC 時的即時檢查：格式、私人 MAC 與是否已被其他網卡使用。
@router.get("/interfaces/check-mac", response_model=MacCheck)
def check_mac(db: DbSession, mac: str, exclude_id: int | None = None) -> MacCheck:
    try:
        normalized = addressing.normalize_mac(mac)
    except AppError:
        return MacCheck(normalized=None, valid=False, is_private=False, conflict=None)
    return MacCheck(
        normalized=normalized,
        valid=True,
        is_private=addressing.is_private_mac(normalized),
        conflict=addressing.mac_conflict(db, normalized, exclude_id),
    )


@router.post("/devices/{device_id}/interfaces", response_model=InterfaceOut, status_code=201)
def create_interface(device_id: int, body: InterfaceIn, db: DbSession) -> InterfaceOut:
    get_or_404(db, Device, device_id, "設備")
    interface = Interface(device_id=device_id)
    _apply(db, interface, device_id, body)
    db.add(interface)
    db.flush()
    discovery.mark_bound(db, interface.mac, interface.id)
    db.commit()
    return _out(db, interface)


@router.put("/interfaces/{interface_id}", response_model=InterfaceOut)
def update_interface(interface_id: int, body: InterfaceIn, db: DbSession) -> InterfaceOut:
    interface = get_or_404(db, Interface, interface_id, "網卡")
    _apply(db, interface, interface.device_id, body)
    discovery.mark_bound(db, interface.mac, interface.id)
    db.commit()
    return _out(db, interface)


# 刪除網卡會連同其 IP 配置一併刪除。
@router.delete("/interfaces/{interface_id}", status_code=204)
def delete_interface(interface_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, Interface, interface_id, "網卡"))
    db.commit()
