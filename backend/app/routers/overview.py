from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AccessRoute, Attachment, NginxSite, Service, Tunnel, TunnelConnector
from app.routers.attachments import AttachmentOut, attachment_out
from app.routers.devices import device_detail, load_device
from app.routers.services import ServiceOut, service_out
from app.schemas import DeviceDetailOut, Ref
from app.services import networking
from app.services.access import service_access_map

router = APIRouter(tags=["devices"])
DbSession = Annotated[Session, Depends(get_db)]


class HostedService(ServiceOut):
    # 服務執行在子設備（例如 Proxmox 主機上的 VM）時為 True
    on_child: bool


class HostedConnector(BaseModel):
    id: int
    install_method: str
    config_path: str | None


class HostedTunnel(Ref):
    # 經過此通道的存取路徑數
    route_count: int
    # 部署在本設備上的 Connector（同一通道可在多台主機備援，這裡只列本機的）
    connectors: list[HostedConnector]


class HostedSite(Ref):
    listen_port: int


class DeviceOverviewOut(DeviceDetailOut):
    services: list[HostedService]
    tunnels: list[HostedTunnel]
    nginx_sites: list[HostedSite]
    attachments: list[AttachmentOut]


# 設備詳細頁一次取得所有區塊，避免手機上多次往返。
# 服務只往下展開一層子設備，對應「實體主機 → VM → 服務」三層模型。
@router.get("/devices/{device_id}/overview", response_model=DeviceOverviewOut)
def device_overview(device_id: int, db: DbSession) -> DeviceOverviewOut:
    device = load_device(db, device_id)
    detail = device_detail(db, device)
    child_ids = [c.id for c in detail.children]
    services = db.scalars(
        select(Service)
        .where(Service.host_device_id.in_([device_id, *child_ids]))
        .order_by(Service.host_device_id != device_id, Service.name)
    ).all()
    # 依通道分組：此設備上有任一 Connector 的通道各列一次
    tunnels = db.scalars(
        select(Tunnel)
        .join(TunnelConnector)
        .where(TunnelConnector.device_id == device_id)
        .distinct()
        .order_by(Tunnel.name)
    ).all()
    sites = db.scalars(
        select(NginxSite)
        .where(NginxSite.host_device_id == device_id)
        .order_by(NginxSite.server_name)
    ).all()
    files = db.scalars(
        select(Attachment).where(Attachment.device_id == device_id).order_by(Attachment.uploaded_at)
    ).all()
    access_map = service_access_map(db)
    nodes = networking.load_nodes(db)
    return DeviceOverviewOut(
        **detail.model_dump(),
        services=[
            HostedService(
                **service_out(db, s, access_map, nodes).model_dump(),
                on_child=s.host_device_id != device_id,
            )
            for s in services
        ],
        tunnels=[
            HostedTunnel(
                id=t.id,
                name=t.name,
                route_count=len(
                    db.scalars(select(AccessRoute.id).where(AccessRoute.tunnel_id == t.id)).all()
                ),
                connectors=[
                    HostedConnector(
                        id=c.id, install_method=c.install_method, config_path=c.config_path
                    )
                    for c in t.connectors
                    if c.device_id == device_id
                ],
            )
            for t in tunnels
        ],
        nginx_sites=[
            HostedSite(id=s.id, name=s.server_name, listen_port=s.listen_port) for s in sites
        ],
        attachments=[attachment_out(a) for a in files],
    )
