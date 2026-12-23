from collections.abc import Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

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
    ServiceNetwork,
    ServicePort,
)
from app.schemas import (
    AppProtocol,
    OptionalLongText,
    OptionalText,
    Ref,
    ServicePortOut,
    ServiceRef,
    Transport,
    port_out,
)

NetworkMode = Literal["bridge", "host", "custom", "service", "container", "none"]
from app.routers.dependencies import (
    DependencyOut,
    dependency_conflicts,
    dependency_map,
    port_dependency_conflicts,
)
from app.services import networking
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
PortNumber = Annotated[int, Field(ge=1, le=65535)]


# 一筆連接埠；帶 id 表示修改既有埠（須屬於此服務），不帶表示新增。協定預設未指定，不依號碼猜測。
class ServicePortIn(BaseModel):
    id: int | None = None
    purpose: OptionalText = None
    host_port: PortNumber | None = None
    container_port: PortNumber | None = None
    transport: Transport = "unspecified"
    app_protocol: AppProtocol = "unspecified"
    notes: OptionalLongText = None


# 對外方式與公開網址不再由使用者填寫，改由存取路徑推導；連接埠以 ports 陣列整組送出
class ServiceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    host_device_id: int
    ports: list[ServicePortIn] = []
    deploy_method: DeployMethod = "docker"
    # Docker 網路模式；None＝未指定。custom 需填 network_name，service／container 需選同主機的 Docker 服務
    network_mode: NetworkMode | None = None
    network_name: OptionalText = None
    network_target_id: int | None = None
    backup_method: OptionalText = None
    monitor_url: UrlText | None = None
    notes: OptionalLongText = None

    # 舊版單一 port 欄位明確拒絕：舊用戶端若照舊送出，靜默忽略會讓使用者以為已保存
    @model_validator(mode="before")
    @classmethod
    def _reject_legacy_port(cls, data: object) -> object:
        if isinstance(data, dict) and "port" in data:
            raise ValueError("port 已改為 ports 陣列，請更新用戶端")
        return data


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
    # 目標服務埠：直接連線與 Tunnel 取路徑指定的埠，經站台取 Location 指定的埠；未指定為 None
    service_port: ServicePortOut | None


class ServiceAccess(BaseModel):
    # 未設定存取網址／僅內網／僅外網／內外網皆可
    scope: Literal["none", "internal", "external", "both"]
    methods: list[Method]
    entries: list[AccessEntry]


# 經此服務發布的其他服務映射（共用此服務的網路時，主機埠由這一端發布）
class PublishedPort(BaseModel):
    service: Ref
    port: ServicePortOut


class ServiceOut(BaseModel):
    id: int
    name: str
    host: Ref
    ports: list[ServicePortOut]
    deploy_method: DeployMethod
    network_mode: NetworkMode | None
    network_name: str | None
    network_target: ServiceRef | None
    # 共用網路時實際發布主機埠的最終服務；自己發布時為 None
    publisher: Ref | None
    # 直接共用此服務網路的服務
    network_users: list[Ref]
    published_ports: list[PublishedPort]
    # 服務關聯：本服務使用的服務、使用本服務的服務（含共用網路的唯讀投影）
    uses: list[DependencyOut]
    used_by: list[DependencyOut]
    backup_method: str | None
    monitor_url: str | None
    notes: str | None
    access: ServiceAccess
    reverse_proxies: list[ReverseProxy]
    # 仍有待確認的舊入口紀錄指向此服務（不計入存取摘要）
    pending_reviews: int


class InternalAccessIn(BaseModel):
    url: str = Field(min_length=1, max_length=600)
    # 建議所依據的服務埠；記為新路徑的目標埠
    service_port_id: int | None = None


_METHOD_ORDER = ["direct", "nginx", "tunnel", "tunnel_nginx"]


# 一個入口實際指向的服務埠：經站台時以匹配的 Location 為準，否則用路徑自己指定的埠
def _target_port(route: AccessRoute, target: Target) -> ServicePortOut | None:
    port = target.location.service_port if target.location else route.service_port
    return port_out(port) if port else None


# 服務輸出直接讀取的關聯；清單類查詢帶上它，避免逐筆載入主機、埠與網路設定
SERVICE_LOAD = (
    joinedload(Service.host),
    selectinload(Service.ports),
    selectinload(Service.network).joinedload(ServiceNetwork.target).joinedload(Service.host),
)


# 組出多個服務的輸出，參照整批查詢後再分給各服務，查詢次數與服務數無關。
# 存取摘要由已確認路徑推導、反向代理由 Nginx Location 反查，都不在服務上另存；
# 反向代理只列明確綁定此服務的規則，只填位址的規則不猜測對應服務。access_map 由呼叫端傳入，清單篩選也要用。
def service_outs(
    db: Session, services: Sequence[Service], access_map: AccessMap
) -> list[ServiceOut]:
    ids = [s.id for s in services]
    nodes = networking.load_nodes(db)
    publishers = {key: networking.publisher_of(nodes, key) for key in nodes}
    users: dict[int, list[networking.Node]] = {}
    for node in sorted(nodes.values(), key=lambda n: n.name):
        if node.mode in networking.SHARED_MODES:
            users.setdefault(node.target_id, []).append(node)
    # 由別的服務發布的映射，歸到實際發布主機埠的服務
    shared_ids = [key for key, publisher in publishers.items() if key != publisher]
    published: dict[int, list[ServicePort]] = {}
    for port in db.scalars(
        select(ServicePort)
        .join(Service)
        .where(ServicePort.service_id.in_(shared_ids), ServicePort.host_port.is_not(None))
        .options(joinedload(ServicePort.service))
        .order_by(Service.name, ServicePort.id)
    ):
        published.setdefault(publishers[port.service_id], []).append(port)
    locations: dict[int, list[NginxLocation]] = {}
    for loc in db.scalars(
        select(NginxLocation)
        .join(NginxSite)
        .where(NginxLocation.service_id.in_(ids))
        .options(joinedload(NginxLocation.site).joinedload(NginxSite.host))
        .order_by(NginxSite.server_name, NginxSite.listen_port, NginxLocation.path)
    ):
        locations.setdefault(loc.service_id, []).append(loc)
    pending = dict(
        db.execute(
            select(AccessReview.service_id, func.count())
            .where(AccessReview.service_id.in_(ids))
            .group_by(AccessReview.service_id)
        ).all()
    )
    dependencies = dependency_map(db, services)
    return [
        _service_out(
            service,
            entries=access_map.get(service.id, []),
            publisher=nodes[publishers[service.id]],
            users=users.get(service.id, []),
            published=published.get(service.id, []),
            dependencies=dependencies[service.id],
            locations=locations.get(service.id, []),
            pending=pending.get(service.id, 0),
        )
        for service in services
    ]


# 單一服務的輸出；與清單走同一條路，兩邊的推導規則不會分歧
def service_out(db: Session, service: Service) -> ServiceOut:
    return service_outs(db, [service], service_access_map(db))[0]


# 只負責把已查好的參照組成輸出，不再查詢
def _service_out(
    service: Service,
    *,
    entries: list[tuple[AccessRoute, Target]],
    publisher: networking.Node,
    users: list[networking.Node],
    published: list[ServicePort],
    dependencies: tuple[list[DependencyOut], list[DependencyOut]],
    locations: list[NginxLocation],
    pending: int,
) -> ServiceOut:
    network = service.network
    target = network.target if network else None
    uses, used_by = dependencies
    return ServiceOut(
        id=service.id,
        name=service.name,
        host=Ref(id=service.host.id, name=service.host.name),
        ports=[port_out(p) for p in service.ports],
        deploy_method=service.deploy_method,
        network_mode=network.mode if network else None,
        network_name=network.name if network else None,
        network_target=ServiceRef(
            id=target.id, name=target.name, host=Ref(id=target.host.id, name=target.host.name)
        )
        if target
        else None,
        publisher=Ref(id=publisher.id, name=publisher.name) if publisher.id != service.id else None,
        network_users=[Ref(id=n.id, name=n.name) for n in users],
        published_ports=[
            PublishedPort(service=Ref(id=p.service.id, name=p.service.name), port=port_out(p))
            for p in published
        ],
        uses=uses,
        used_by=used_by,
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
                    service_port=_target_port(route, target),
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


# 仍指定這些服務埠為目標的存取路徑與 Location；刪除埠或服務前用來列出參照者
def port_references(db: Session, port_ids: set[int]) -> list[dict]:
    if not port_ids:
        return []
    conflicts = [
        {"kind": "存取網址", "id": route.endpoint_id, "name": route_url(route)}
        for route in db.scalars(
            select(AccessRoute).where(AccessRoute.service_port_id.in_(port_ids))
        )
    ]
    conflicts += [
        {
            "kind": "Nginx 規則",
            "id": loc.id,
            "name": f"{loc.site.server_name}:{loc.site.listen_port} {loc.path}",
        }
        for loc in db.scalars(
            select(NginxLocation).where(NginxLocation.service_port_id.in_(port_ids))
        )
    ]
    conflicts += port_dependency_conflicts(db, port_ids)
    return conflicts


# 寫入欄位與連接埠，所有檢查都在修改物件前完成，錯誤不留下部分資料：
# 每筆至少一個埠號、系統服務沒有容器埠；同服務「主機埠＋傳輸協定」唯一，純容器埠以「容器埠＋傳輸協定」去重（409）。
# 連接埠依 id 差異更新而不是整批刪除重建，讓存取路徑與 Location 的指定保持有效；
# 被移除的埠若仍被指定為目標就 409 並列出參照者。
def _apply(db: Session, service: Service, body: ServiceIn) -> None:
    if db.get(Device, body.host_device_id) is None:
        raise AppError(422, "invalid_reference", "執行主機不存在", field="host_device_id")
    existing = {p.id: p for p in service.ports}
    seen: set[tuple] = set()
    for i, item in enumerate(body.ports):
        field = f"ports.{i}."
        if item.id is not None and item.id not in existing:
            raise AppError(422, "invalid_reference", "連接埠不屬於此服務", field=f"{field}id")
        if item.host_port is None and item.container_port is None:
            raise AppError(
                422, "port_number_required", "請填寫主機埠或容器埠", field=f"{field}host_port"
            )
        if body.deploy_method == "system" and item.container_port is not None:
            raise AppError(
                422,
                "container_port_not_applicable",
                "系統服務沒有容器埠",
                field=f"{field}container_port",
            )
        if item.host_port is not None:
            key, column, label = ("host", item.host_port, item.transport), "host_port", "主機埠"
        else:
            key = ("container", item.container_port, item.transport)
            column, label = "container_port", "容器埠"
        if key in seen:
            raise AppError(
                409, "duplicate_port", f"已有相同傳輸協定的{label}", field=f"{field}{column}"
            )
        seen.add(key)
    networking.validate(
        db,
        networking.Node(
            id=service.id,
            name=body.name,
            host_id=body.host_device_id,
            deploy=body.deploy_method,
            mode=body.network_mode,
            target_id=body.network_target_id,
            ports=[
                networking.PortDraft(p.host_port, p.container_port, p.transport) for p in body.ports
            ],
        ),
        body.network_name,
    )
    removed = set(existing) - {item.id for item in body.ports}
    conflicts = port_references(db, removed)
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(
            409, "port_referenced", f"連接埠仍被指定為目標：{names}", conflicts=conflicts
        )
    network_fields = {"network_mode", "network_name", "network_target_id"}
    for key, value in body.model_dump(exclude={"ports", *network_fields}).items():
        setattr(service, key, value)
    networking.apply_network(service, body.network_mode, body.network_name, body.network_target_id)
    ports = []
    for item in body.ports:
        port = existing.get(item.id) if item.id is not None else None
        port = port or ServicePort()
        for key, value in item.model_dump(exclude={"id"}).items():
            setattr(port, key, value)
        ports.append(port)
    service.ports = ports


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
    query = select(Service).options(*SERVICE_LOAD).order_by(Service.name)
    if host_device_id is not None:
        query = query.where(Service.host_device_id == host_device_id)
    if deploy_method:
        query = query.where(Service.deploy_method == deploy_method)
    access_map = service_access_map(db)
    needle = q.strip().lower()
    matched = []
    for service in db.scalars(query):
        entries = access_map.get(service.id, [])
        if not matches_filters(entries, scope, via):
            continue
        texts = [service.name] + [target.url for _, target in entries]
        if needle and not any(needle in t.lower() for t in texts):
            continue
        matched.append(service)
    return service_outs(db, matched, access_map)


# 單一服務；存取摘要即時由所有路徑推導
@router.get("/{service_id}", response_model=ServiceOut)
def get_service(service_id: int, db: DbSession) -> ServiceOut:
    service = get_or_404(db, Service, service_id, "服務")
    return service_out(db, service)


# 新增服務；不建立任何存取網址，內網網址由建議端點經使用者確認後才建立
@router.post("", response_model=ServiceOut, status_code=201)
def create_service(body: ServiceIn, db: DbSession) -> ServiceOut:
    service = Service()
    _apply(db, service, body)
    db.add(service)
    db.commit()
    return service_out(db, service)


# 修改服務欄位；存取網址另外在網址管理維護
@router.put("/{service_id}", response_model=ServiceOut)
def update_service(service_id: int, body: ServiceIn, db: DbSession) -> ServiceOut:
    service = get_or_404(db, Service, service_id, "服務")
    _apply(db, service, body)
    db.commit()
    db.expire_all()
    return service_out(db, service)


# 仍被 Nginx Location、存取路徑、待確認紀錄、服務關聯參照，或有其他服務共用它的網路時不能刪除，並列出參照者。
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
    conflicts += [
        {"kind": "共用網路", "id": n.service.id, "name": n.service.name}
        for n in db.scalars(
            select(ServiceNetwork).where(ServiceNetwork.target_service_id == service_id)
        )
    ]
    conflicts += dependency_conflicts(db, service_id)
    if conflicts:
        names = "、".join(c["name"] for c in conflicts)
        raise AppError(409, "service_referenced", f"仍被參照：{names}", conflicts=conflicts)
    db.delete(service)
    db.commit()


# 可用來產生網址建議的服務埠：有主機埠、應用協定為 HTTP／HTTPS 且不是 UDP。
# 純容器埠（主機上連不到）、未指定或其他用途的埠不建議，避免把 DNS、SSH 等埠當成網頁入口。
def _web_ports(service: Service) -> list[ServicePort]:
    return [
        p
        for p in service.ports
        if p.host_port is not None and p.app_protocol in ("http", "https") and p.transport != "udp"
    ]


# 依服務的 HTTP／HTTPS 主機埠與執行主機的每個 IP 建議 upstream 位址（依埠、再依位址排序）；
# 指定 service_port_id 時只列該埠，選到非 Web 埠就沒有建議。只是建議，由使用者採用，不反解析容器名稱；
# 容器位址（例如 http://app:8000）由使用者手填。
@router.get("/{service_id}/upstream-suggestions", response_model=list[str])
def upstream_suggestions(
    service_id: int, db: DbSession, service_port_id: int | None = None
) -> list[str]:
    service = get_or_404(db, Service, service_id, "服務")
    ports = _web_ports(service)
    if service_port_id is not None:
        if all(p.id != service_port_id for p in service.ports):
            raise AppError(422, "invalid_reference", "服務埠不屬於此服務", field="service_port_id")
        ports = [p for p in ports if p.id == service_port_id]
    ips = _host_ips(db, service)
    return [f"{p.app_protocol}://{ip}:{p.host_port}" for p in ports for ip in ips]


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


class AccessSuggestion(BaseModel):
    url: str
    ip: str
    service_port: ServicePortOut


# 內網直接連線建議：已配置 IP × HTTP／HTTPS 主機埠，各產生一個根網址候選（協定取埠的應用協定）；
# 已有同網址、指向此服務的內網直接連線就不再建議。只是建議，建立需使用者確認（見下方端點）。
@router.get("/{service_id}/access-suggestions", response_model=list[AccessSuggestion])
def access_suggestions(service_id: int, db: DbSession) -> list[AccessSuggestion]:
    service = get_or_404(db, Service, service_id, "服務")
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
    ips = _host_ips(db, service)
    result = []
    for port in _web_ports(service):
        for ip in ips:
            url = endpoint_url(UrlKey(port.app_protocol, ip, port.host_port, "/"))
            if url not in existing:
                result.append(AccessSuggestion(url=url, ip=ip, service_port=port_out(port)))
    return result


# 使用者確認內網建議後建立：網址已存在（例如已有同網址的外網紀錄）就沿用並新增內網路徑，
# 已有相同的內網直接連線時 409。建議所依據的服務埠記為路徑的目標埠（須屬於此服務）。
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
        "service_port_id": body.service_port_id,
        "nginx_site_id": None,
        "tunnel_id": None,
        "notes": None,
    }
    attach_route(db, endpoint, route, body_route)
    commit_access(db)
    return {"endpoint_id": endpoint.id, "route_id": route.id, "url": endpoint_url(key)}
