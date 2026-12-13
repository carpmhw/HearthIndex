import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import (
    Device,
    IpAssignment,
    NginxSite,
    Service,
    Tunnel,
    TunnelConnector,
    TunnelHostname,
)
from app.routers.nginx import SnapshotIn, SnapshotOut
from app.schemas import OptionalAddress, OptionalLongText, OptionalText, Ref
from app.services import snapshots
from app.services.nginx_routing import hostname_target
from app.services.secrets_guard import ensure_no_secret

router = APIRouter(tags=["tunnels"])
DbSession = Annotated[Session, Depends(get_db)]

OWNER = "tunnel"
_HOSTNAME = re.compile(r"^(\*\.)?([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")


ConfigMethod = Literal["dashboard", "config_yml"]
InstallMethod = Literal["docker", "system"]


# 一筆 cloudflared 部署；帶 id 表示保留既有 Connector，不帶表示新增。
class ConnectorIn(BaseModel):
    id: int | None = None
    device_id: int
    install_method: InstallMethod = "docker"
    config_path: OptionalAddress = None
    notes: OptionalLongText = None


# 通道與其完整 Connector 集合一起送出：新增時與第一筆部署同一交易建立，
# 編輯時以最終集合取代（保留帶 id 的筆數），集合不可為空，避免先刪後加造成沒有部署的空窗。
class TunnelIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    tunnel_uuid: OptionalText = None
    config_method: ConfigMethod = "dashboard"
    created_on: date | None = None
    notes: OptionalLongText = None
    connectors: list[ConnectorIn] = Field(min_length=1)

    # Tunnel ID 若填寫必須是 UUID，並統一成小寫。
    @field_validator("tunnel_uuid")
    @classmethod
    def _valid_uuid(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            return str(uuid.UUID(value))
        except ValueError:
            raise ValueError("Tunnel ID 必須是 UUID 格式") from None


class HostnameIn(BaseModel):
    hostname: str = Field(min_length=1, max_length=255)
    service_id: int | None = None
    nginx_site_id: int | None = None
    internal_address: str = Field(min_length=1, max_length=255)
    access_protected: bool = False
    notes: OptionalLongText = None

    # 主機名稱不含協定與路徑，統一小寫。
    @field_validator("hostname")
    @classmethod
    def _valid_hostname(cls, value: str) -> str:
        value = value.strip().lower()
        if not _HOSTNAME.match(value):
            raise ValueError("主機名稱格式不正確，請只填網域（不含 https:// 與路徑）")
        return value


class HostnameOut(BaseModel):
    id: int
    tunnel_id: int
    hostname: str
    service: Ref | None
    nginx_site: Ref | None
    internal_address: str
    access_protected: bool
    notes: str | None


class ConnectorOut(BaseModel):
    id: int
    device: Ref
    install_method: InstallMethod
    config_path: str | None
    notes: str | None


class TunnelOut(BaseModel):
    id: int
    name: str
    tunnel_uuid: str | None
    config_method: ConfigMethod
    created_on: date | None
    notes: str | None
    modified_at: datetime | None
    connectors: list[ConnectorOut]
    hostnames: list[HostnameOut]


class PathSegment(BaseModel):
    kind: Literal["hostname", "tunnel", "nginx_site", "service", "device"]
    id: int
    label: str
    link: str
    # 需要人工核對的說明（例如手選服務與 Nginx 根路徑規則不一致）；沒有時為 None
    note: str | None = None


class SiteSuggestion(BaseModel):
    id: int
    server_name: str
    listen_port: int
    host_name: str


# 公開網址輸出。
def hostname_out(h: TunnelHostname) -> HostnameOut:
    return HostnameOut(
        id=h.id,
        tunnel_id=h.tunnel_id,
        hostname=h.hostname,
        service=Ref(id=h.service.id, name=h.service.name) if h.service else None,
        nginx_site=Ref(id=h.nginx_site.id, name=h.nginx_site.server_name) if h.nginx_site else None,
        internal_address=h.internal_address,
        access_protected=h.access_protected,
        notes=h.notes,
    )


# Tunnel 輸出；修改時間取最新設定快照。
def tunnel_out(db: Session, tunnel: Tunnel) -> TunnelOut:
    current = snapshots.latest(db, OWNER, tunnel.id)
    return TunnelOut(
        id=tunnel.id,
        name=tunnel.name,
        tunnel_uuid=tunnel.tunnel_uuid,
        config_method=tunnel.config_method,
        created_on=tunnel.created_on,
        notes=tunnel.notes,
        modified_at=current.created_at if current else None,
        connectors=[
            ConnectorOut(
                id=c.id,
                device=Ref(id=c.device.id, name=c.device.name),
                install_method=c.install_method,
                config_path=c.config_path,
                notes=c.notes,
            )
            for c in tunnel.connectors
        ],
        hostnames=[hostname_out(h) for h in tunnel.hostnames],
    )


# 寫入通道與 Connector 集合。所有檢查（設備存在、Connector 屬於此通道、設定檔路徑只用於本機管理、
# 機密偵測）都在修改前完成，任何錯誤都不會留下部分變更；Tunnel ID 重複時回滾並回 409。
# 未列在集合中的既有 Connector 由 delete-orphan 刪除，帶 id 的保留原 id。
def _apply_tunnel(db: Session, tunnel: Tunnel, body: TunnelIn) -> None:
    existing = {c.id: c for c in tunnel.connectors}
    seen: set[int] = set()
    for i, item in enumerate(body.connectors):
        if item.id is not None and (item.id not in existing or item.id in seen):
            raise AppError(
                422, "invalid_reference", "Connector 不屬於此 Tunnel", field=f"connectors.{i}.id"
            )
        if item.id is not None:
            seen.add(item.id)
        if db.get(Device, item.device_id) is None:
            raise AppError(
                422, "invalid_reference", "執行設備不存在", field=f"connectors.{i}.device_id"
            )
        if item.config_path and body.config_method != "config_yml":
            raise AppError(
                422,
                "config_path_not_applicable",
                "只有本機 config.yml 管理的 Tunnel 才能填設定檔路徑",
                field=f"connectors.{i}.config_path",
            )
        ensure_no_secret(item.config_path, f"connectors.{i}.config_path")
        ensure_no_secret(item.notes, f"connectors.{i}.notes")
    ensure_no_secret(body.notes, "notes")
    for key, value in body.model_dump(exclude={"connectors"}).items():
        setattr(tunnel, key, value)
    connectors = []
    for item in body.connectors:
        connector = existing[item.id] if item.id is not None else TunnelConnector()
        for key, value in item.model_dump(exclude={"id"}).items():
            setattr(connector, key, value)
        connectors.append(connector)
    tunnel.connectors = connectors
    db.add(tunnel)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(
            409, "duplicate_tunnel_id", "Tunnel ID 已存在", field="tunnel_uuid"
        ) from None


@router.get("/tunnels", response_model=list[TunnelOut])
def list_tunnels(db: DbSession) -> list[TunnelOut]:
    return [tunnel_out(db, t) for t in db.scalars(select(Tunnel).order_by(Tunnel.name))]


@router.get("/tunnels/{tunnel_id}", response_model=TunnelOut)
def get_tunnel(tunnel_id: int, db: DbSession) -> TunnelOut:
    return tunnel_out(db, get_or_404(db, Tunnel, tunnel_id, "Tunnel"))


@router.post("/tunnels", response_model=TunnelOut, status_code=201)
def create_tunnel(body: TunnelIn, db: DbSession) -> TunnelOut:
    tunnel = Tunnel()
    _apply_tunnel(db, tunnel, body)
    return tunnel_out(db, tunnel)


@router.put("/tunnels/{tunnel_id}", response_model=TunnelOut)
def update_tunnel(tunnel_id: int, body: TunnelIn, db: DbSession) -> TunnelOut:
    tunnel = get_or_404(db, Tunnel, tunnel_id, "Tunnel")
    _apply_tunnel(db, tunnel, body)
    db.refresh(tunnel)
    return tunnel_out(db, tunnel)


# 刪除 Tunnel 連同其 Connector、公開網址與快照（前端會先顯示將刪除的公開網址數量請使用者確認）；
# 執行設備本身不受影響。
@router.delete("/tunnels/{tunnel_id}", status_code=204)
def delete_tunnel(tunnel_id: int, db: DbSession) -> None:
    tunnel = get_or_404(db, Tunnel, tunnel_id, "Tunnel")
    snapshots.delete_all(db, OWNER, tunnel_id)
    db.delete(tunnel)
    db.commit()


@router.get("/tunnels/{tunnel_id}/snapshots", response_model=list[SnapshotOut])
def tunnel_snapshots(tunnel_id: int, db: DbSession) -> list[SnapshotOut]:
    get_or_404(db, Tunnel, tunnel_id, "Tunnel")
    return [SnapshotOut.model_validate(s) for s in snapshots.history(db, OWNER, tunnel_id)]


# 存 Tunnel 設定快照（例如 config.yml）；含 TunnelSecret、token 或私鑰時拒絕，只引用憑證檔路徑則允許。
@router.post("/tunnels/{tunnel_id}/snapshots", response_model=SnapshotOut)
def save_tunnel_snapshot(
    tunnel_id: int, body: SnapshotIn, request: Request, db: DbSession
) -> SnapshotOut:
    get_or_404(db, Tunnel, tunnel_id, "Tunnel")
    snapshot = snapshots.save(
        db, OWNER, tunnel_id, body.content, request.app.state.runtime.clock.now()
    )
    db.commit()
    return SnapshotOut.model_validate(snapshot)


# 寫入公開網址：對應服務與 Nginx 站台須存在；主機名稱全域唯一。
def _apply_hostname(db: Session, record: TunnelHostname, body: HostnameIn) -> None:
    if body.service_id is not None and db.get(Service, body.service_id) is None:
        raise AppError(422, "invalid_reference", "服務不存在", field="service_id")
    if body.nginx_site_id is not None and db.get(NginxSite, body.nginx_site_id) is None:
        raise AppError(422, "invalid_reference", "Nginx 站台不存在", field="nginx_site_id")
    ensure_no_secret(body.notes, "notes")
    for key, value in body.model_dump().items():
        setattr(record, key, value)
    db.add(record)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_hostname", "此公開網址已登記", field="hostname") from None
    db.refresh(record)


@router.post("/tunnels/{tunnel_id}/hostnames", response_model=HostnameOut, status_code=201)
def create_hostname(tunnel_id: int, body: HostnameIn, db: DbSession) -> HostnameOut:
    get_or_404(db, Tunnel, tunnel_id, "Tunnel")
    record = TunnelHostname(tunnel_id=tunnel_id)
    _apply_hostname(db, record, body)
    return hostname_out(record)


@router.put("/tunnel-hostnames/{hostname_id}", response_model=HostnameOut)
def update_hostname(hostname_id: int, body: HostnameIn, db: DbSession) -> HostnameOut:
    record = get_or_404(db, TunnelHostname, hostname_id, "公開網址")
    _apply_hostname(db, record, body)
    return hostname_out(record)


@router.delete("/tunnel-hostnames/{hostname_id}", status_code=204)
def delete_hostname(hostname_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, TunnelHostname, hostname_id, "公開網址"))
    db.commit()


# 依內部位址建議「經由」的 Nginx 站台：位址的 IP 屬於某站台執行主機的 IP 配置，且 Port 等於站台監聽 Port。
@router.get("/nginx-suggestions", response_model=list[SiteSuggestion])
def suggest_sites(address: str, db: DbSession) -> list[SiteSuggestion]:
    parts = urlsplit(address if "://" in address else f"http://{address}")
    if not parts.hostname:
        return []
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return []
    device_ids = {
        a.interface.device_id
        for a in db.scalars(select(IpAssignment).where(IpAssignment.ip == parts.hostname))
    }
    sites = db.scalars(
        select(NginxSite).where(
            NginxSite.host_device_id.in_(device_ids), NginxSite.listen_port == port
        )
    )
    return [
        SiteSuggestion(
            id=s.id, server_name=s.server_name, listen_port=s.listen_port, host_name=s.host.name
        )
        for s in sites
    ]


# 公開網址的完整對外路徑：公開網址 → Tunnel → Nginx（若有）→ 服務 → 執行主機 → 「安裝於」上層。
# 服務依共用解析：手選服務優先並保留，未手選時只取站台根路徑 `/` 規則的服務；兩者不一致時標示待核對。
@router.get("/tunnel-hostnames/{hostname_id}/path", response_model=list[PathSegment])
def hostname_path(hostname_id: int, db: DbSession) -> list[PathSegment]:
    record = get_or_404(db, TunnelHostname, hostname_id, "公開網址")
    path = [
        PathSegment(
            kind="hostname",
            id=record.id,
            label=record.hostname,
            link=f"/tunnels/{record.tunnel_id}",
        ),
        PathSegment(
            kind="tunnel",
            id=record.tunnel_id,
            label=record.tunnel.name,
            link=f"/tunnels/{record.tunnel_id}",
        ),
    ]
    site = record.nginx_site
    if site is not None:
        path.append(
            PathSegment(
                kind="nginx_site",
                id=site.id,
                label=f"Nginx {site.server_name}",
                link=f"/nginx-sites/{site.id}",
            )
        )
    target = hostname_target(record)
    service = target.service
    if service is not None:
        note = (
            f"Nginx 根路徑 / 指向「{target.conflict.name}」，與此公開網址指定的服務不同，待核對"
            if target.conflict
            else None
        )
        path.append(
            PathSegment(
                kind="service",
                id=service.id,
                label=service.name,
                link=f"/services/{service.id}",
                note=note,
            )
        )
        device: Device | None = service.host
        seen: set[int] = set()
        while device is not None and device.id not in seen:
            seen.add(device.id)
            path.append(
                PathSegment(
                    kind="device", id=device.id, label=device.name, link=f"/devices/{device.id}"
                )
            )
            device = db.get(Device, device.installed_in_id) if device.installed_in_id else None
    return path
