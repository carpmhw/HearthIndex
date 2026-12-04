from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import Device, DiscoveredHost, Interface, IpAssignment
from app.routers.devices import apply_device_input
from app.schemas import ConnectionType, DeviceIn, OptionalText
from app.services import addressing, discovery

router = APIRouter(prefix="/discovered-hosts", tags=["discovered-hosts"])
DbSession = Annotated[Session, Depends(get_db)]

HostStatus = Literal["pending", "bound", "ignored"]


class DiscoveredOut(BaseModel):
    id: int
    mac: str
    is_private_mac: bool
    last_ip: str | None
    vendor: str | None
    first_seen_at: datetime
    last_seen_at: datetime
    status: HostStatus
    device_id: int | None
    device_name: str | None


class RegisterIn(BaseModel):
    device: DeviceIn
    label: OptionalText = None
    connection_type: ConnectionType = "wired"
    create_ip: bool = True


class BindIn(BaseModel):
    device_id: int
    # 指定時取代該網卡原本的 MAC（例如手機換了 MAC）；未指定時新增一張網卡。
    interface_id: int | None = None


# 待確認紀錄輸出；已綁定時帶上設備名稱。
def _out(db: Session, host: DiscoveredHost) -> DiscoveredOut:
    interface = db.get(Interface, host.interface_id) if host.interface_id else None
    return DiscoveredOut(
        id=host.id,
        mac=host.mac,
        is_private_mac=addressing.is_private_mac(host.mac),
        last_ip=host.last_ip,
        vendor=host.vendor,
        first_seen_at=host.first_seen_at,
        last_seen_at=host.last_seen_at,
        status=host.status,
        device_id=interface.device_id if interface else None,
        device_name=interface.device.name if interface else None,
    )


# 只有待確認的項目可以登記或綁定。
def _pending(db: Session, host_id: int) -> DiscoveredHost:
    host = get_or_404(db, DiscoveredHost, host_id, "待確認設備")
    if host.status != "pending":
        raise AppError(409, "not_pending", "此項目已處理過")
    return host


@router.get("", response_model=list[DiscoveredOut])
def list_hosts(db: DbSession, status: HostStatus = "pending") -> list[DiscoveredOut]:
    hosts = db.scalars(
        select(DiscoveredHost)
        .where(DiscoveredHost.status == status)
        .order_by(DiscoveredHost.last_seen_at.desc())
    )
    return [_out(db, h) for h in hosts]


# 登記為新設備：在同一交易建立設備、此 MAC 的網卡，並可選擇以最近 IP 建立 DHCP 保留配置。
@router.post("/{host_id}/register", response_model=DiscoveredOut)
def register(host_id: int, body: RegisterIn, db: DbSession) -> DiscoveredOut:
    host = _pending(db, host_id)
    addressing.ensure_mac_available(db, host.mac)
    device = Device()
    apply_device_input(db, device, body.device)
    interface = Interface(mac=host.mac, label=body.label, connection_type=body.connection_type)
    device.interfaces.append(interface)
    db.add(device)
    if body.create_ip and host.last_ip:
        ip = addressing.parse_ip(host.last_ip)
        network = addressing.find_network_for_ip(db, ip)
        if network is None:
            raise AppError(
                422, "ip_outside_network", "最近 IP 不在任何網段，請取消建立 IP", field="ip"
            )
        addressing.ensure_ip_available(db, network.id, int(ip))
        interface.ip_assignments.append(
            IpAssignment(network_id=network.id, ip=str(ip), ip_int=int(ip), kind="dhcp_reservation")
        )
    db.flush()
    discovery.mark_bound(db, host.mac, interface.id)
    db.commit()
    return _out(db, host)


# 綁到既有設備：新增網卡，或取代指定網卡的 MAC；取代時舊 MAC 的待確認紀錄維持不變。
@router.post("/{host_id}/bind", response_model=DiscoveredOut)
def bind(host_id: int, body: BindIn, db: DbSession) -> DiscoveredOut:
    host = _pending(db, host_id)
    device = get_or_404(db, Device, body.device_id, "設備")
    addressing.ensure_mac_available(db, host.mac)
    if body.interface_id is None:
        interface = Interface(mac=host.mac)
        device.interfaces.append(interface)
    else:
        interface = db.get(Interface, body.interface_id)
        if interface is None or interface.device_id != device.id:
            raise AppError(422, "invalid_interface", "網卡不屬於此設備", field="interface_id")
        interface.mac = host.mac
    db.flush()
    discovery.mark_bound(db, host.mac, interface.id)
    db.commit()
    return _out(db, host)


# 忽略（例如訪客手機）：不再列在待確認、不再通知。
@router.post("/{host_id}/ignore", response_model=DiscoveredOut)
def ignore(host_id: int, db: DbSession) -> DiscoveredOut:
    host = _pending(db, host_id)
    host.status = "ignored"
    db.commit()
    return _out(db, host)


# 取消忽略：回到待確認；notified 維持為真，因此不會再發一次通知。
@router.post("/{host_id}/unignore", response_model=DiscoveredOut)
def unignore(host_id: int, db: DbSession) -> DiscoveredOut:
    host = get_or_404(db, DiscoveredHost, host_id, "待確認設備")
    if host.status != "ignored":
        raise AppError(409, "not_ignored", "此項目不在已忽略清單")
    host.status = "pending"
    db.commit()
    return _out(db, host)
