import re
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import AccessReview, AccessRoute, Device, NginxLocation, NginxSite, Service
from app.schemas import (
    OptionalAddress,
    OptionalLongText,
    OptionalText,
    Ref,
    ServicePortOut,
    port_out,
)
from app.services import snapshots
from app.services.access import access_references, ensure_port_of_service
from app.services.secrets_guard import ensure_no_secret

router = APIRouter(prefix="/nginx-sites", tags=["nginx"])
# 單筆 Location 以自身 id 操作，不必帶站台 id
locations_router = APIRouter(prefix="/nginx-locations", tags=["nginx"])
DbSession = Annotated[Session, Depends(get_db)]

OWNER = "nginx_site"
SslSource = Literal["none", "letsencrypt", "cloudflare_origin", "self_signed", "other"]

# Location 前綴：以 / 起始、不含空白；保留大小寫與尾斜線，不正規化
LocationPath = Annotated[str, Field(min_length=1, max_length=255, pattern=r"^/\S*$")]
# upstream 位址：HTTP／HTTPS 加 IPv4、主機名、容器名稱（可含底線）、localhost 或 [IPv6]，
# 可帶 Port 與路徑；不允許帳密（user:pass@），避免把憑證存進紀錄。
_UPSTREAM = re.compile(
    r"^https?://(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?)"
    r"(?::(\d{1,5}))?(?:/\S*)?$"
)


class NginxSiteIn(BaseModel):
    host_device_id: int
    server_name: str = Field(min_length=1, max_length=255)
    listen_port: int = Field(default=80, ge=1, le=65535)
    ssl_source: SslSource = "none"
    config_path: OptionalText = None
    notes: OptionalLongText = None


class LocationIn(BaseModel):
    path: LocationPath
    upstream: OptionalAddress = None
    service_id: int | None = None
    # 綁定服務的目標埠（選填），須屬於 service_id；未選埠的規則照常運作
    service_port_id: int | None = None
    notes: OptionalLongText = None

    # 位址格式在輸入邊界檢查一次；Port 需在 1–65535
    @field_validator("upstream")
    @classmethod
    def _valid_upstream(cls, value: str | None) -> str | None:
        if value is None:
            return None
        match = _UPSTREAM.match(value)
        if match is None or (match.group(2) and not 1 <= int(match.group(2)) <= 65535):
            raise ValueError(
                "upstream 位址需為 http:// 或 https:// 開頭的 IP、主機名或容器名稱，可加 Port 與路徑"
            )
        return value


class LocationOut(BaseModel):
    id: int
    site_id: int
    path: str
    upstream: str | None
    service: Ref | None
    service_port: ServicePortOut | None
    notes: str | None


class NginxSiteOut(BaseModel):
    id: int
    host: Ref
    server_name: str
    listen_port: int
    ssl_source: SslSource
    config_path: str | None
    notes: str | None
    modified_at: datetime | None
    locations: list[LocationOut]


class SnapshotIn(BaseModel):
    content: str = Field(min_length=1, max_length=200_000)


class SnapshotOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    content: str
    created_at: datetime


# Location 輸出；服務只帶 id 與名稱供連結。
def location_out(location: NginxLocation) -> LocationOut:
    service = location.service
    return LocationOut(
        id=location.id,
        site_id=location.site_id,
        path=location.path,
        upstream=location.upstream,
        service=Ref(id=service.id, name=service.name) if service else None,
        service_port=port_out(location.service_port) if location.service_port else None,
        notes=location.notes,
    )


# 站台輸出；修改時間取最新一版設定快照的時間，規則依路徑排序。
def site_out(db: Session, site: NginxSite) -> NginxSiteOut:
    current = snapshots.latest(db, OWNER, site.id)
    return NginxSiteOut(
        id=site.id,
        host=Ref(id=site.host.id, name=site.host.name),
        server_name=site.server_name,
        listen_port=site.listen_port,
        ssl_source=site.ssl_source,
        config_path=site.config_path,
        notes=site.notes,
        modified_at=current.created_at if current else None,
        locations=[location_out(loc) for loc in site.locations],
    )


# 寫入欄位：主機須存在，備註也做機密偵測；同主機 server_name + Port 重複時 409。
def _apply_and_commit(db: Session, site: NginxSite, body: NginxSiteIn) -> None:
    if db.get(Device, body.host_device_id) is None:
        raise AppError(422, "invalid_reference", "執行主機不存在", field="host_device_id")
    ensure_no_secret(body.notes, "notes")
    for key, value in body.model_dump().items():
        setattr(site, key, value)
    db.add(site)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(
            409,
            "duplicate_site",
            "同一主機上已有相同 server_name 與 Port 的站台",
            field="server_name",
        ) from None


@router.get("", response_model=list[NginxSiteOut])
def list_sites(db: DbSession) -> list[NginxSiteOut]:
    sites = db.scalars(select(NginxSite).order_by(NginxSite.server_name, NginxSite.listen_port))
    return [site_out(db, s) for s in sites]


@router.get("/{site_id}", response_model=NginxSiteOut)
def get_site(site_id: int, db: DbSession) -> NginxSiteOut:
    return site_out(db, get_or_404(db, NginxSite, site_id, "Nginx 站台"))


@router.post("", response_model=NginxSiteOut, status_code=201)
def create_site(body: NginxSiteIn, db: DbSession) -> NginxSiteOut:
    site = NginxSite()
    _apply_and_commit(db, site, body)
    return site_out(db, site)


@router.put("/{site_id}", response_model=NginxSiteOut)
def update_site(site_id: int, body: NginxSiteIn, db: DbSession) -> NginxSiteOut:
    site = get_or_404(db, NginxSite, site_id, "Nginx 站台")
    _apply_and_commit(db, site, body)
    db.refresh(site)
    return site_out(db, site)


# 刪除站台連同其快照與 Location 規則（規則以 CASCADE 隨站台刪除），服務不受影響；
# 仍被任何存取路徑（含只在內網直接經 Nginx 的路徑）或待確認紀錄參照時拒絕並列出網址。
@router.delete("/{site_id}", status_code=204)
def delete_site(site_id: int, db: DbSession) -> None:
    site = get_or_404(db, NginxSite, site_id, "Nginx 站台")
    conflicts = access_references(
        db, AccessRoute.nginx_site_id, AccessReview.nginx_site_id, site_id
    )
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(409, "site_referenced", f"仍被存取網址使用：{names}", conflicts=conflicts)
    snapshots.delete_all(db, OWNER, site_id)
    db.delete(site)
    db.commit()


@router.get("/{site_id}/snapshots", response_model=list[SnapshotOut])
def site_snapshots(site_id: int, db: DbSession) -> list[SnapshotOut]:
    get_or_404(db, NginxSite, site_id, "Nginx 站台")
    return [SnapshotOut.model_validate(s) for s in snapshots.history(db, OWNER, site_id)]


# 存設定快照：內容未變時不新增；含機密時 422 並指出行號。
@router.post("/{site_id}/snapshots", response_model=SnapshotOut)
def save_snapshot(site_id: int, body: SnapshotIn, request: Request, db: DbSession) -> SnapshotOut:
    get_or_404(db, NginxSite, site_id, "Nginx 站台")
    snapshot = snapshots.save(
        db, OWNER, site_id, body.content, request.app.state.runtime.clock.now()
    )
    db.commit()
    return SnapshotOut.model_validate(snapshot)


# 寫入 Location：位址與服務至少一項、服務須存在、目標埠須屬於該服務、位址與備註做機密偵測；同站台路徑重複時 409。
def _apply_location(db: Session, location: NginxLocation, body: LocationIn) -> LocationOut:
    if body.upstream is None and body.service_id is None:
        raise AppError(
            422, "location_target_required", "請填寫 upstream 位址或選擇對應服務", field="upstream"
        )
    if body.service_id is not None and db.get(Service, body.service_id) is None:
        raise AppError(422, "invalid_reference", "服務不存在", field="service_id")
    ensure_port_of_service(db, body.service_id, body.service_port_id)
    ensure_no_secret(body.upstream, "upstream")
    ensure_no_secret(body.notes, "notes")
    for key, value in body.model_dump().items():
        setattr(location, key, value)
    db.add(location)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(
            409, "duplicate_location", "此站台已有相同路徑的規則", field="path"
        ) from None
    db.refresh(location)
    return location_out(location)


@router.post("/{site_id}/locations", response_model=LocationOut, status_code=201)
def create_location(site_id: int, body: LocationIn, db: DbSession) -> LocationOut:
    get_or_404(db, NginxSite, site_id, "Nginx 站台")
    return _apply_location(db, NginxLocation(site_id=site_id), body)


@locations_router.put("/{location_id}", response_model=LocationOut)
def update_location(location_id: int, body: LocationIn, db: DbSession) -> LocationOut:
    return _apply_location(db, get_or_404(db, NginxLocation, location_id, "Location 規則"), body)


@locations_router.delete("/{location_id}", status_code=204)
def delete_location(location_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, NginxLocation, location_id, "Location 規則"))
    db.commit()
