import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import AccessEndpoint, AccessReview, AccessRoute, Device
from app.schemas import OptionalAddress, OptionalLongText, Ref, ServicePortOut, port_out
from app.services.access import (
    UrlKey,
    attach_route,
    commit_access,
    endpoint_url,
    find_endpoint,
    is_ip,
    load_routes,
    parse_endpoint_url,
    route_targets,
)
from app.services.secrets_guard import ensure_no_secret

router = APIRouter(tags=["access"])
DbSession = Annotated[Session, Depends(get_db)]

Scope = Literal["internal", "external"]
Method = Literal["direct", "nginx", "tunnel", "tunnel_nginx"]
DnsProvider = Literal["cloudflare", "internal", "other", "unknown"]
CfProxy = Literal["proxied", "dns_only"]


class RouteIn(BaseModel):
    scope: Scope
    method: Method
    dns_provider: DnsProvider | None = None
    cf_proxy: CfProxy | None = None
    access_protected: bool = False
    internal_address: OptionalAddress = None
    service_id: int | None = None
    # 直接連線或 Tunnel 直達服務時的目標埠，須屬於 service_id
    service_port_id: int | None = None
    nginx_site_id: int | None = None
    tunnel_id: int | None = None
    notes: OptionalLongText = None


class EndpointIn(BaseModel):
    url: str = Field(min_length=1, max_length=600)
    notes: OptionalLongText = None

    # 網址格式在輸入邊界正規化一次；之後一律以 UrlKey 處理
    @field_validator("url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        return endpoint_url(parse_endpoint_url(value))


class EndpointCreate(EndpointIn):
    # 新增網址時可一併建立路徑；任何一條不合法就整筆不寫入
    routes: list[RouteIn] = []


class LocationRef(BaseModel):
    id: int
    path: str


class TargetOut(BaseModel):
    url: str
    path: str
    location: LocationRef | None
    service: Ref | None


class RouteOut(BaseModel):
    id: int
    endpoint_id: int
    url: str
    scope: Scope
    method: Method
    dns_provider: DnsProvider | None
    cf_proxy: CfProxy | None
    access_protected: bool
    internal_address: str | None
    service: Ref | None
    service_port: ServicePortOut | None
    nginx_site: Ref | None
    tunnel: Ref | None
    notes: str | None
    targets: list[TargetOut]


class EndpointOut(BaseModel):
    id: int
    url: str
    scheme: str
    host: str
    port: int
    path: str
    is_ip: bool
    notes: str | None
    routes: list[RouteOut]


class PathSegment(BaseModel):
    kind: Literal["endpoint", "tunnel", "nginx_site", "location", "service", "device"]
    id: int
    label: str
    link: str


class TracePath(BaseModel):
    url: str
    segments: list[PathSegment]


class ReviewOut(BaseModel):
    id: int
    source: str
    source_id: int
    reason: Literal["missing_url", "conflict", "unparsable"]
    original: dict
    service: Ref | None
    nginx_site: Ref | None
    tunnel: Ref | None


class ResolveIn(BaseModel):
    url: str = Field(min_length=1, max_length=600)
    route: RouteIn

    # 與 EndpointIn 相同，在輸入邊界正規化
    @field_validator("url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        return endpoint_url(parse_endpoint_url(value))


# 網址紀錄的正規化欄位
def _key(endpoint: AccessEndpoint) -> UrlKey:
    return UrlKey(endpoint.scheme, endpoint.host, endpoint.port, endpoint.path)


# 站台參照以「server_name:Port」顯示，同名不同 Port 的站台才分得出來
def _site_ref(site) -> Ref | None:
    return Ref(id=site.id, name=f"{site.server_name}:{site.listen_port}") if site else None


# 路徑輸出，含解析後的目標（經站台時列出匹配與展開的 Location）
def route_out(route: AccessRoute) -> RouteOut:
    return RouteOut(
        id=route.id,
        endpoint_id=route.endpoint_id,
        url=endpoint_url(_key(route.endpoint)),
        scope=route.scope,
        method=route.method,
        dns_provider=route.dns_provider,
        cf_proxy=route.cf_proxy,
        access_protected=route.access_protected,
        internal_address=route.internal_address,
        service=Ref(id=route.service.id, name=route.service.name) if route.service else None,
        service_port=port_out(route.service_port) if route.service_port else None,
        nginx_site=_site_ref(route.nginx_site),
        tunnel=Ref(id=route.tunnel.id, name=route.tunnel.name) if route.tunnel else None,
        notes=route.notes,
        targets=[
            TargetOut(
                url=t.url,
                path=t.path,
                location=LocationRef(id=t.location.id, path=t.location.path)
                if t.location
                else None,
                service=Ref(id=t.service.id, name=t.service.name) if t.service else None,
            )
            for t in route_targets(route)
        ],
    )


# 網址輸出，含每條路徑與其解析結果
def endpoint_out(endpoint: AccessEndpoint) -> EndpointOut:
    return EndpointOut(
        id=endpoint.id,
        url=endpoint_url(_key(endpoint)),
        scheme=endpoint.scheme,
        host=endpoint.host,
        port=endpoint.port,
        path=endpoint.path,
        is_ip=is_ip(endpoint.host),
        notes=endpoint.notes,
        routes=[route_out(r) for r in endpoint.routes],
    )


# 等價網址已存在（且不是自己）時 409，並附上既有紀錄供前端提供入口
def _existing_conflict(db: Session, key: UrlKey, exclude: int | None = None) -> None:
    found = find_endpoint(db, key)
    if found is not None and found.id != exclude:
        url = endpoint_url(key)
        raise AppError(
            409,
            "duplicate_endpoint",
            f"已有相同的存取網址：{url}",
            field="url",
            conflicts=[{"kind": "存取網址", "id": found.id, "name": url}],
        )


# 網址清單：可依完整網址、備註或路徑指向的服務、站台、通道名稱搜尋
@router.get("/access-endpoints", response_model=list[EndpointOut])
def list_endpoints(db: DbSession, q: str = "") -> list[EndpointOut]:
    load_routes(db)
    endpoints = db.scalars(
        select(AccessEndpoint).order_by(
            AccessEndpoint.host, AccessEndpoint.port, AccessEndpoint.path, AccessEndpoint.scheme
        )
    )
    needle = q.strip().lower()
    result = []
    for endpoint in endpoints:
        out = endpoint_out(endpoint)
        texts = (
            [out.url, out.notes or ""]
            + [
                ref.name
                for r in out.routes
                for ref in (r.service, r.nginx_site, r.tunnel, *(t.service for t in r.targets))
                if ref
            ]
            + [t.url for r in out.routes for t in r.targets]
        )
        if needle and not any(needle in t.lower() for t in texts):
            continue
        result.append(out)
    return result


# 單一網址與其路徑、解析結果
@router.get("/access-endpoints/{endpoint_id}", response_model=EndpointOut)
def get_endpoint(endpoint_id: int, db: DbSession) -> EndpointOut:
    return endpoint_out(get_or_404(db, AccessEndpoint, endpoint_id, "存取網址"))


# 新增網址（可一併建立路徑）；等價網址已存在時 409 並附上既有紀錄
@router.post("/access-endpoints", response_model=EndpointOut, status_code=201)
def create_endpoint(body: EndpointCreate, db: DbSession) -> EndpointOut:
    key = parse_endpoint_url(body.url)
    _existing_conflict(db, key)
    ensure_no_secret(body.notes, "notes")
    endpoint = AccessEndpoint(**key._asdict(), notes=body.notes)
    db.add(endpoint)
    for i, item in enumerate(body.routes):
        attach_route(db, endpoint, AccessRoute(), item.model_dump(), field_prefix=f"routes.{i}.")
    commit_access(db)
    db.refresh(endpoint)
    return endpoint_out(endpoint)


# 修改網址本身；改成 IP 時清除各路徑不再適用的 DNS、Proxy 與 Access，改成網域時未填的 DNS 記為不詳
@router.put("/access-endpoints/{endpoint_id}", response_model=EndpointOut)
def update_endpoint(endpoint_id: int, body: EndpointIn, db: DbSession) -> EndpointOut:
    endpoint = get_or_404(db, AccessEndpoint, endpoint_id, "存取網址")
    key = parse_endpoint_url(body.url)
    _existing_conflict(db, key, exclude=endpoint.id)
    ensure_no_secret(body.notes, "notes")
    for field, value in key._asdict().items():
        setattr(endpoint, field, value)
    endpoint.notes = body.notes
    for route in endpoint.routes:
        if is_ip(key.host):
            route.dns_provider = None
            route.cf_proxy = None
            route.access_protected = False
        elif route.dns_provider is None:
            route.dns_provider = "unknown"
    commit_access(db)
    db.refresh(endpoint)
    return endpoint_out(endpoint)


# 刪除網址只連帶刪除所屬路徑；服務、站台、通道不受影響
@router.delete("/access-endpoints/{endpoint_id}", status_code=204)
def delete_endpoint(endpoint_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, AccessEndpoint, endpoint_id, "存取網址"))
    db.commit()


# 在既有網址下新增一條路徑；規則同 attach_route
@router.post("/access-endpoints/{endpoint_id}/routes", response_model=RouteOut, status_code=201)
def create_route(endpoint_id: int, body: RouteIn, db: DbSession) -> RouteOut:
    endpoint = get_or_404(db, AccessEndpoint, endpoint_id, "存取網址")
    route = AccessRoute()
    attach_route(db, endpoint, route, body.model_dump())
    commit_access(db)
    db.refresh(route)
    return route_out(route)


# 修改路徑；切換方式時前端需清除不適用的關聯，後端遇到殘留會回 422，不會默默保留矛盾資料
@router.put("/access-routes/{route_id}", response_model=RouteOut)
def update_route(route_id: int, body: RouteIn, db: DbSession) -> RouteOut:
    route = get_or_404(db, AccessRoute, route_id, "存取路徑")
    attach_route(db, route.endpoint, route, body.model_dump())
    commit_access(db)
    db.refresh(route)
    return route_out(route)


# 刪除單一路徑；網址與同網址的其他路徑保留
@router.delete("/access-routes/{route_id}", status_code=204)
def delete_route(route_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, AccessRoute, route_id, "存取路徑"))
    db.commit()


# 路徑的完整追蹤：每個目標一列，網址 → Tunnel → Nginx 站台 → Location → 服務 → 主機 → 「安裝於」上層。
# 沒有匹配規則或規則未綁服務時停在已知的最後一段。
@router.get("/access-routes/{route_id}/path", response_model=list[TracePath])
def route_path(route_id: int, db: DbSession) -> list[TracePath]:
    route = get_or_404(db, AccessRoute, route_id, "存取路徑")
    paths = []
    for target in route_targets(route):
        segments = [
            PathSegment(
                kind="endpoint",
                id=route.endpoint_id,
                label=target.url,
                link=f"/access/{route.endpoint_id}",
            )
        ]
        if route.tunnel:
            segments.append(
                PathSegment(
                    kind="tunnel",
                    id=route.tunnel.id,
                    label=route.tunnel.name,
                    link=f"/tunnels/{route.tunnel.id}",
                )
            )
        if route.nginx_site:
            site = route.nginx_site
            segments.append(
                PathSegment(
                    kind="nginx_site",
                    id=site.id,
                    label=f"Nginx {site.server_name}",
                    link=f"/nginx-sites/{site.id}",
                )
            )
            if target.location:
                segments.append(
                    PathSegment(
                        kind="location",
                        id=target.location.id,
                        label=target.location.path,
                        link=f"/nginx-sites/{site.id}",
                    )
                )
        if target.service:
            segments.append(
                PathSegment(
                    kind="service",
                    id=target.service.id,
                    label=target.service.name,
                    link=f"/services/{target.service.id}",
                )
            )
            device: Device | None = target.service.host
            seen: set[int] = set()
            while device is not None and device.id not in seen:
                seen.add(device.id)
                segments.append(
                    PathSegment(
                        kind="device", id=device.id, label=device.name, link=f"/devices/{device.id}"
                    )
                )
                device = db.get(Device, device.installed_in_id) if device.installed_in_id else None
        paths.append(TracePath(url=target.url, segments=segments))
    return paths


# 待確認紀錄輸出；原值照遷移時保存的 JSON 還原，供核對
def review_out(review: AccessReview) -> ReviewOut:
    return ReviewOut(
        id=review.id,
        source=review.source,
        source_id=review.source_id,
        reason=review.reason,
        original=json.loads(review.original),
        service=Ref(id=review.service.id, name=review.service.name) if review.service else None,
        nginx_site=_site_ref(review.nginx_site),
        tunnel=Ref(id=review.tunnel.id, name=review.tunnel.name) if review.tunnel else None,
    )


# 待確認紀錄清單（升級時無法唯一判斷的舊入口）
@router.get("/access-reviews", response_model=list[ReviewOut])
def list_reviews(db: DbSession) -> list[ReviewOut]:
    return [review_out(r) for r in db.scalars(select(AccessReview).order_by(AccessReview.id))]


# 核對待確認紀錄：以使用者確認後的網址與路徑建立（網址已存在則沿用），並在同一交易中刪除待確認紀錄
@router.post("/access-reviews/{review_id}/resolve", response_model=EndpointOut)
def resolve_review(review_id: int, body: ResolveIn, db: DbSession) -> EndpointOut:
    review = get_or_404(db, AccessReview, review_id, "待確認紀錄")
    key = parse_endpoint_url(body.url)
    endpoint = find_endpoint(db, key)
    if endpoint is None:
        endpoint = AccessEndpoint(**key._asdict())
        db.add(endpoint)
    attach_route(db, endpoint, AccessRoute(), body.route.model_dump(), field_prefix="route.")
    db.delete(review)
    commit_access(db)
    db.refresh(endpoint)
    return endpoint_out(endpoint)


# 捨棄待確認紀錄（例如舊的對外宣告已不適用）；只刪除本筆，不影響服務與其他路徑
@router.delete("/access-reviews/{review_id}", status_code=204)
def dismiss_review(review_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, AccessReview, review_id, "待確認紀錄"))
    db.commit()
