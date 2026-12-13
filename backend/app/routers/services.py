from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import (
    AccessEndpoint,
    AccessReview,
    AccessRoute,
    Device,
    Interface,
    IpAssignment,
    NginxLocation,
    NginxSite,
    Service,
)
from app.schemas import OptionalLongText, OptionalText, Ref
from app.services.access import (
    Target,
    UrlKey,
    access_scope,
    attach_route,
    commit_access,
    endpoint_url,
    find_endpoint,
    matches_filters,
    parse_endpoint_url,
    review_label,
    route_url,
    service_access_map,
)

router = APIRouter(prefix="/services", tags=["services"])
DbSession = Annotated[Session, Depends(get_db)]

DeployMethod = Literal["docker", "system"]
Method = Literal["direct", "nginx", "tunnel", "tunnel_nginx"]
UrlText = Annotated[str, Field(pattern=r"^https?://\S+$", max_length=255)]
AccessMap = dict[int, list[tuple[AccessRoute, Target]]]


# 對外方式與公開網址不再由使用者填寫，改由存取路徑推導
class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    host_device_id: int
    port: int | None = Field(default=None, ge=1, le=65535)
    deploy_method: DeployMethod = "docker"
    backup_method: OptionalText = None
    monitor_url: UrlText | None = None
    notes: OptionalLongText = None


# 一條明確綁定此服務的 Location；id 為站台 id（供連結），同站台多條規則各列一筆。
class ReverseProxy(BaseModel):
    id: int
    location_id: int
    path: str
    server_name: str
    listen_port: int
    host_name: str


# 抵達此服務的一個入口：有效網址（經站台展開子 Location 時為子網址）與其路徑的範圍、方式與經過的元件
class AccessEntry(BaseModel):
    endpoint_id: int
    route_id: int
    url: str
    scope: Literal["internal", "external"]
    method: Method
    dns_provider: str | None
    cf_proxy: str | None
    access_protected: bool
    tunnel: Ref | None
    nginx_site: Ref | None
    location_path: str | None


class ServiceAccess(BaseModel):
    # 未設定存取網址／僅內網／僅外網／內外網皆可
    scope: Literal["none", "internal", "external", "both"]
    methods: list[Method]
    entries: list[AccessEntry]


class ServiceOut(BaseModel):
    id: int
    name: str
    host: Ref
    port: int | None
    deploy_method: DeployMethod
    backup_method: str | None
    monitor_url: str | None
    notes: str | None
    access: ServiceAccess
    reverse_proxies: list[ReverseProxy]
    # 仍有待確認的舊入口紀錄指向此服務（不計入存取摘要）
    pending_reviews: int


class InternalAccessIn(BaseModel):
    url: str = Field(min_length=1, max_length=600)


_METHOD_ORDER = ["direct", "nginx", "tunnel", "tunnel_nginx"]


# 組出服務輸出：存取摘要由已確認路徑推導、反向代理由 Nginx Location 反查，都不在服務上另存。
# 反向代理只列明確綁定此服務的規則；只填位址的規則不猜測對應服務。access_map 由呼叫端一次算好傳入。
def service_out(db: Session, service: Service, access_map: AccessMap) -> ServiceOut:
    locations = db.scalars(
        select(NginxLocation)
        .join(NginxSite)
        .where(NginxLocation.service_id == service.id)
        .order_by(NginxSite.server_name, NginxSite.listen_port, NginxLocation.path)
    ).all()
    entries = access_map.get(service.id, [])
    pending = len(
        db.scalars(select(AccessReview.id).where(AccessReview.service_id == service.id)).all()
    )
    return ServiceOut(
        id=service.id,
        name=service.name,
        host=Ref(id=service.host.id, name=service.host.name),
        port=service.port,
        deploy_method=service.deploy_method,
        backup_method=service.backup_method,
        monitor_url=service.monitor_url,
        notes=service.notes,
        access=ServiceAccess(
            scope=access_scope(entries),
            methods=[m for m in _METHOD_ORDER if any(r.method == m for r, _ in entries)],
            entries=[
                AccessEntry(
                    endpoint_id=route.endpoint_id,
                    route_id=route.id,
                    url=target.url,
                    scope=route.scope,
                    method=route.method,
                    dns_provider=route.dns_provider,
                    cf_proxy=route.cf_proxy,
                    access_protected=route.access_protected,
                    tunnel=Ref(id=route.tunnel.id, name=route.tunnel.name)
                    if route.tunnel
                    else None,
                    nginx_site=(
                        Ref(
                            id=route.nginx_site.id,
                            name=f"{route.nginx_site.server_name}:{route.nginx_site.listen_port}",
                        )
                        if route.nginx_site
                        else None
                    ),
                    location_path=target.location.path if target.location else None,
                )
                for route, target in entries
            ],
        ),
        reverse_proxies=[
            ReverseProxy(
                id=loc.site.id,
                location_id=loc.id,
                path=loc.path,
                server_name=loc.site.server_name,
                listen_port=loc.site.listen_port,
                host_name=loc.site.host.name,
            )
            for loc in locations
        ],
        pending_reviews=pending,
    )


# 寫入欄位：執行主機須存在。
def _apply(db: Session, service: Service, body: ServiceIn) -> None:
    if db.get(Device, body.host_device_id) is None:
        raise AppError(422, "invalid_reference", "執行主機不存在", field="host_device_id")
    for key, value in body.model_dump().items():
        setattr(service, key, value)


# 服務清單：依執行主機、部署方式、可達網路與連線方式篩選，關鍵字比對名稱與完整存取網址。
# 範圍與方式同時指定時須由同一條路徑符合；結果以服務去重。
@router.get("", response_model=list[ServiceOut])
def list_services(
    db: DbSession,
    q: str = "",
    host_device_id: int | None = None,
    deploy_method: DeployMethod | None = None,
    scope: Literal["unset", "internal", "external", "both"] | None = None,
    via: Literal["direct", "nginx", "tunnel"] | None = None,
) -> list[ServiceOut]:
    query = select(Service).order_by(Service.name)
    if host_device_id is not None:
        query = query.where(Service.host_device_id == host_device_id)
    if deploy_method:
        query = query.where(Service.deploy_method == deploy_method)
    access_map = service_access_map(db)
    needle = q.strip().lower()
    result = []
    for service in db.scalars(query):
        entries = access_map.get(service.id, [])
        if not matches_filters(entries, scope, via):
            continue
        texts = [service.name] + [target.url for _, target in entries]
        if needle and not any(needle in t.lower() for t in texts):
            continue
        result.append(service_out(db, service, access_map))
    return result


# 單一服務；存取摘要即時由所有路徑推導
@router.get("/{service_id}", response_model=ServiceOut)
def get_service(service_id: int, db: DbSession) -> ServiceOut:
    service = get_or_404(db, Service, service_id, "服務")
    return service_out(db, service, service_access_map(db))


# 新增服務；不建立任何存取網址，內網網址由建議端點經使用者確認後才建立
@router.post("", response_model=ServiceOut, status_code=201)
def create_service(body: ServiceIn, db: DbSession) -> ServiceOut:
    service = Service()
    _apply(db, service, body)
    db.add(service)
    db.commit()
    return service_out(db, service, service_access_map(db))


# 修改服務欄位；存取網址另外在網址管理維護
@router.put("/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, body: ServiceIn, db: DbSession) -> ServiceOut:
    service = get_or_404(db, Service, service_id, "服務")
    _apply(db, service, body)
    db.commit()
    db.refresh(service)
    return service_out(db, service, service_access_map(db))


# 仍被 Nginx Location、存取路徑或待確認紀錄參照時不能刪除，並列出參照者。
@router.delete("/{service_id}", status_code=204)
def delete_service(service_id: int, db: DbSession) -> None:
    service = get_or_404(db, Service, service_id, "服務")
    conflicts = [
        {
            "kind": "Nginx 規則",
            "id": loc.id,
            "name": f"{loc.site.server_name}:{loc.site.listen_port} {loc.path}",
        }
        for loc in db.scalars(select(NginxLocation).where(NginxLocation.service_id == service_id))
    ]
    conflicts += [
        {"kind": "存取網址", "id": route.endpoint_id, "name": route_url(route)}
        for route in db.scalars(select(AccessRoute).where(AccessRoute.service_id == service_id))
    ]
    conflicts += [
        {"kind": "待確認紀錄", "id": review.id, "name": review_label(review)}
        for review in db.scalars(select(AccessReview).where(AccessReview.service_id == service_id))
    ]
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(409, "service_referenced", f"仍被參照：{names}", conflicts=conflicts)
    db.delete(service)
    db.commit()


# 依服務執行主機的每個 IP 與服務 Port 建議 upstream 位址（多 IP 全列為候選，依位址排序）；
# 只是建議，由使用者採用，不反解析容器名稱。服務沒有 Port 時只給 IP。
@router.get("/{service_id}/upstream-suggestions", response_model=list[str])
def upstream_suggestions(service_id: int, db: DbSession) -> list[str]:
    service = get_or_404(db, Service, service_id, "服務")
    suffix = f":{service.port}" if service.port else ""
    return [f"http://{ip}{suffix}" for ip in _host_ips(db, service)]


# 服務執行主機已配置的 IP（去重、依位址排序）
def _host_ips(db: Session, service: Service) -> list[str]:
    return list(
        db.scalars(
            select(IpAssignment.ip)
            .join(Interface)
            .where(Interface.device_id == service.host_device_id)
            .order_by(IpAssignment.ip_int)
            .distinct()
        )
    )


# 內網直接連線建議：主機有配置 IP 且服務有 Port 時，每個 IP 一個 http 根網址候選；
# 已有同網址、指向此服務的內網直接連線就不再建議。只是建議，建立需使用者確認（見下方端點）。
@router.get("/{service_id}/access-suggestions", response_model=list[str])
def access_suggestions(service_id: int, db: DbSession) -> list[str]:
    service = get_or_404(db, Service, service_id, "服務")
    if not service.port:
        return []
    existing = {
        route_url(r)
        for r in db.scalars(
            select(AccessRoute).where(
                AccessRoute.service_id == service_id,
                AccessRoute.scope == "internal",
                AccessRoute.method == "direct",
            )
        )
    }
    urls = [endpoint_url(UrlKey("http", ip, service.port, "/")) for ip in _host_ips(db, service)]
    return [u for u in urls if u not in existing]


# 使用者確認內網建議後建立：網址已存在（例如已有同網址的外網紀錄）就沿用並新增內網路徑，
# 已有相同的內網直接連線時 409。
@router.post("/{service_id}/internal-access", status_code=201)
def create_internal_access(service_id: int, body: InternalAccessIn, db: DbSession) -> dict:
    get_or_404(db, Service, service_id, "服務")
    try:
        key = parse_endpoint_url(body.url)
    except ValueError as error:
        raise AppError(422, "invalid_url", str(error), field="url") from None
    endpoint = find_endpoint(db, key)
    if endpoint is None:
        endpoint = AccessEndpoint(**key._asdict())
        db.add(endpoint)
    route = AccessRoute()
    body_route = {
        "scope": "internal",
        "method": "direct",
        "dns_provider": None,
        "cf_proxy": None,
        "access_protected": False,
        "internal_address": None,
        "service_id": service_id,
        "nginx_site_id": None,
        "tunnel_id": None,
        "notes": None,
    }
    attach_route(db, endpoint, route, body_route)
    commit_access(db)
    return {"endpoint_id": endpoint.id, "route_id": route.id, "url": endpoint_url(key)}
