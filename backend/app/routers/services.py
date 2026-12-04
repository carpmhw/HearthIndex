from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import Device, NginxSite, Service, TunnelHostname
from app.schemas import OptionalLongText, OptionalText, Ref

router = APIRouter(prefix="/services", tags=["services"])
DbSession = Annotated[Session, Depends(get_db)]

DeployMethod = Literal["docker", "system"]
Exposure = Literal["none", "tunnel", "direct_port"]
UrlText = Annotated[str, Field(pattern=r"^https?://\S+$", max_length=255)]


class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    host_device_id: int
    port: int | None = Field(default=None, ge=1, le=65535)
    deploy_method: DeployMethod = "docker"
    exposure: Exposure = "none"
    direct_public_url: UrlText | None = None
    backup_method: OptionalText = None
    monitor_url: UrlText | None = None
    notes: OptionalLongText = None


class PublicUrl(BaseModel):
    hostname_id: int
    hostname: str
    tunnel_id: int
    tunnel_name: str
    access_protected: bool


class ReverseProxy(BaseModel):
    id: int
    server_name: str
    listen_port: int
    host_name: str


class ServiceOut(BaseModel):
    id: int
    name: str
    host: Ref
    port: int | None
    deploy_method: DeployMethod
    exposure: Exposure
    direct_public_url: str | None
    backup_method: str | None
    monitor_url: str | None
    notes: str | None
    public_urls: list[PublicUrl]
    reverse_proxies: list[ReverseProxy]
    # 對外方式為 Tunnel 但還沒有任何公開網址對應到此服務
    missing_tunnel_hostname: bool


# 組出服務輸出：公開網址與反向代理都從 Tunnel 公開網址、Nginx 站台反查，不在服務上另存。
def service_out(db: Session, service: Service) -> ServiceOut:
    hostnames = db.scalars(
        select(TunnelHostname)
        .where(TunnelHostname.service_id == service.id)
        .order_by(TunnelHostname.hostname)
    ).all()
    sites = db.scalars(
        select(NginxSite)
        .where(NginxSite.upstream_service_id == service.id)
        .order_by(NginxSite.server_name)
    ).all()
    return ServiceOut(
        id=service.id,
        name=service.name,
        host=Ref(id=service.host.id, name=service.host.name),
        port=service.port,
        deploy_method=service.deploy_method,
        exposure=service.exposure,
        direct_public_url=service.direct_public_url,
        backup_method=service.backup_method,
        monitor_url=service.monitor_url,
        notes=service.notes,
        public_urls=[
            PublicUrl(
                hostname_id=h.id,
                hostname=h.hostname,
                tunnel_id=h.tunnel_id,
                tunnel_name=h.tunnel.name,
                access_protected=h.access_protected,
            )
            for h in hostnames
        ],
        reverse_proxies=[
            ReverseProxy(
                id=s.id, server_name=s.server_name, listen_port=s.listen_port, host_name=s.host.name
            )
            for s in sites
        ],
        missing_tunnel_hostname=service.exposure == "tunnel" and not hostnames,
    )


# 寫入欄位：執行主機須存在；只有「直接開 Port」才能手動填公開網址（Tunnel 的公開網址由 Tunnel 紀錄帶入）。
def _apply(db: Session, service: Service, body: ServiceIn) -> None:
    if db.get(Device, body.host_device_id) is None:
        raise AppError(422, "invalid_reference", "執行主機不存在", field="host_device_id")
    if body.direct_public_url and body.exposure != "direct_port":
        raise AppError(
            422,
            "public_url_not_allowed",
            "只有對外方式為「直接開 Port」才能手動填公開網址",
            field="direct_public_url",
        )
    for key, value in body.model_dump().items():
        setattr(service, key, value)


# 服務清單：可依執行主機、部署方式、對外方式篩選，關鍵字比對名稱與公開網址。
@router.get("", response_model=list[ServiceOut])
def list_services(
    db: DbSession,
    q: str = "",
    host_device_id: int | None = None,
    deploy_method: DeployMethod | None = None,
    exposure: Exposure | None = None,
) -> list[ServiceOut]:
    query = select(Service).order_by(Service.name)
    if host_device_id is not None:
        query = query.where(Service.host_device_id == host_device_id)
    if deploy_method:
        query = query.where(Service.deploy_method == deploy_method)
    if exposure:
        query = query.where(Service.exposure == exposure)
    needle = q.strip().lower()
    result = []
    for service in db.scalars(query):
        out = service_out(db, service)
        texts = [out.name, out.direct_public_url or ""] + [u.hostname for u in out.public_urls]
        if needle and not any(needle in t.lower() for t in texts):
            continue
        result.append(out)
    return result


@router.get("/{service_id}", response_model=ServiceOut)
def get_service(service_id: int, db: DbSession) -> ServiceOut:
    return service_out(db, get_or_404(db, Service, service_id, "服務"))


@router.post("", response_model=ServiceOut, status_code=201)
def create_service(body: ServiceIn, db: DbSession) -> ServiceOut:
    service = Service()
    _apply(db, service, body)
    db.add(service)
    db.commit()
    return service_out(db, service)


@router.put("/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, body: ServiceIn, db: DbSession) -> ServiceOut:
    service = get_or_404(db, Service, service_id, "服務")
    _apply(db, service, body)
    db.commit()
    db.refresh(service)
    return service_out(db, service)


# 仍被 Nginx 站台或 Tunnel 公開網址參照時不能刪除，並列出參照者。
@router.delete("/{service_id}", status_code=204)
def delete_service(service_id: int, db: DbSession) -> None:
    service = get_or_404(db, Service, service_id, "服務")
    conflicts = [
        {"kind": "公開網址", "id": h.id, "name": h.hostname}
        for h in db.scalars(select(TunnelHostname).where(TunnelHostname.service_id == service_id))
    ] + [
        {"kind": "Nginx 站台", "id": s.id, "name": s.server_name}
        for s in db.scalars(select(NginxSite).where(NginxSite.upstream_service_id == service_id))
    ]
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(409, "service_referenced", f"仍被參照：{names}", conflicts=conflicts)
    db.delete(service)
    db.commit()
