from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.icons import DeviceIcon
from app.models import (
    AccessRoute,
    DependencyKind,
    Device,
    DeviceType,
    Interface,
    IpAssignment,
    Network,
    Service,
    ServiceDependency,
    ServiceNetwork,
    ServicePort,
)
from app.schemas import Ref, device_icon
from app.services import addressing, networking
from app.services.access import load_routes, route_targets, route_url
from app.services.devices import INACTIVE_STATUSES

router = APIRouter(prefix="/graphs", tags=["graphs"])
DbSession = Annotated[Session, Depends(get_db)]

GraphKind = Literal["hosts", "exposure", "power", "zones", "wiring", "dependencies"]
# 連線語意：flow＝依序經過的轉送；deployment＝Connector 部署；proxy＝已登記的代理轉發；
# publish＝共用網路時發布者把主機埠交給實際監聽的服務；shared_network、gateway、scrape、dependency 為服務層關聯
EdgeKind = Literal[
    "flow",
    "deployment",
    "proxy",
    "publish",
    "shared_network",
    "gateway",
    "scrape",
    "dependency",
]
NodeKind = Literal[
    "device",
    "service",
    "nginx_site",
    "tunnel",
    "hostname",
    "url",
    "zone",
    "location",
    "proxy",
    "address",
]
# 服務關聯的有效資料流向（相對於 source→target）；只在依賴圖帶出，其他圖為 None
Flow = Literal["forward", "reverse", "both", "none"]
CONNECTION_LABELS = {"wired": "有線", "2.4g": "2.4G", "5g": "5G", "6g": "6G"}


class GraphNode(BaseModel):
    id: str
    kind: NodeKind
    label: str
    sublabel: str | None = None
    link: str
    group: str | None = None
    # 只有設備節點有圖示（實際顯示的圖示）；服務、主機名稱等節點為 None
    icon: DeviceIcon | None = None


class GraphEdge(BaseModel):
    # 連線識別：一般為「起點->終點」；服務關聯用關聯 id，同一對服務的多筆關聯（平行邊）各自一條
    id: str
    source: str
    target: str
    label: str | None = None
    kind: EdgeKind = "flow"
    # 依賴圖的資料流向；source／target 仍是原依賴方向，前端依模式產生展示用連線
    flow: Flow | None = None


class GraphOut(BaseModel):
    kind: GraphKind
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    # 實體接線圖專用：有網卡但沒有任何接線紀錄的設備
    unwired: list[Ref] = []


class _Builder:
    """收集節點與連線並去除重複；inactive 記錄已淘汰／已轉出的設備節點。"""

    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[str, GraphEdge] = {}
        self.inactive: set[str] = set()

    # 加入設備節點並回傳 id。
    def device(self, device: Device) -> str:
        node_id = f"device:{device.id}"
        self.nodes.setdefault(
            node_id,
            GraphNode(
                id=node_id,
                kind="device",
                label=device.name,
                sublabel=device.type.name,
                link=f"/devices/{device.id}",
                icon=device_icon(device),
            ),
        )
        if device.status in INACTIVE_STATUSES:
            self.inactive.add(node_id)
        return node_id

    # 加入服務節點並回傳 id；副標列出所有連接埠（沒有埠時不顯示）。
    # by_host 時副標改為執行主機，供依賴圖區分不同主機上的同名服務。
    def service(self, service: Service, by_host: bool = False) -> str:
        node_id = f"service:{service.id}"
        if by_host:
            port = service.host.name
        else:
            port = (
                "Port " + "、".join(_port_text(p) for p in service.ports) if service.ports else None
            )
        self.nodes.setdefault(
            node_id,
            GraphNode(
                id=node_id,
                kind="service",
                label=service.name,
                sublabel=port,
                link=f"/services/{service.id}",
            ),
        )
        return node_id

    # 加入其他種類節點並回傳 id。
    def node(self, node: GraphNode) -> str:
        self.nodes.setdefault(node.id, node)
        return node.id

    # 加入連線；預設同一對節點只保留一條，帶 key（例如關聯 id）時以 key 去重，平行邊才不會互相覆蓋。
    # flow 只有依賴圖會帶，不參與去重。
    def edge(
        self,
        source: str,
        target: str,
        label: str | None = None,
        kind: EdgeKind = "flow",
        key: str | None = None,
        flow: Flow | None = None,
    ) -> None:
        edge_id = key or f"{source}->{target}"
        self.edges.setdefault(
            edge_id,
            GraphEdge(id=edge_id, source=source, target=target, label=label, kind=kind, flow=flow),
        )

    # 隱藏已淘汰設備時，連同只能經由它們到達的下游節點一起移除。
    def build(
        self, kind: GraphKind, include_retired: bool, unwired: list[Ref] | None = None
    ) -> GraphOut:
        removed = set() if include_retired else set(self.inactive)
        changed = True
        while changed:
            changed = False
            for node_id in self.nodes:
                if node_id in removed:
                    continue
                incoming = [e.source for e in self.edges.values() if e.target == node_id]
                if incoming and all(s in removed for s in incoming):
                    removed.add(node_id)
                    changed = True
        return GraphOut(
            kind=kind,
            nodes=[n for i, n in self.nodes.items() if i not in removed],
            edges=[
                e
                for e in self.edges.values()
                if e.source not in removed and e.target not in removed
            ],
            unwired=unwired or [],
        )


# 連接埠的精簡寫法：主機埠（有容器映射時「主機→容器」）、純容器埠加「容器」，傳輸協定有指定才標示
def _port_text(port: ServicePort) -> str:
    if port.host_port is None:
        text = f"容器 {port.container_port}"
    elif port.container_port is None:
        text = str(port.host_port)
    else:
        text = f"{port.host_port}→{port.container_port}"
    return text if port.transport == "unspecified" else f"{text}/{port.transport.upper()}"


# 連接埠名稱：有用途時加在前面
def _port_name(port: ServicePort) -> str:
    return f"{port.purpose} {_port_text(port)}" if port.purpose else _port_text(port)


# 進入服務的連線標籤：沿用原本的範圍標籤，指定了目標埠時加上用途與埠，讓多埠服務看得出各入口打到哪個埠
def _into_service(label: str | None, port: ServicePort | None) -> str | None:
    if port is None:
        return label
    return f"{label}・{_port_name(port)}" if label else _port_name(port)


# 服務關聯的連線語意依內建類型的穩定代碼判斷；自訂類型與其他內建類型一律是一般依賴
_RELATION_KINDS: dict[str, EdgeKind] = {
    "proxy": "proxy",
    "metrics_scrape": "scrape",
    "gateway": "gateway",
}


def _relation_kind(relation: ServiceDependency) -> EdgeKind:
    return _RELATION_KINDS.get(relation.kind.code or "", "dependency")


# 關聯標籤：類型名稱、已知目標埠與路徑
def _relation_label(relation: ServiceDependency) -> str:
    parts = [relation.kind.name]
    if relation.target_port:
        parts.append(_port_name(relation.target_port))
    if relation.path:
        parts.append(relation.path)
    return "・".join(parts)


class _Relations:
    """一次載入的服務關聯與共用網路，供依賴圖與存取圖的延伸共用。"""

    def __init__(self, db: Session) -> None:
        relations = db.scalars(
            select(ServiceDependency)
            .options(
                selectinload(ServiceDependency.kind),
                selectinload(ServiceDependency.target_port),
                selectinload(ServiceDependency.target).selectinload(Service.host),
            )
            .order_by(ServiceDependency.id)
        ).all()
        self.by_source: dict[int, list[ServiceDependency]] = {}
        for relation in relations:
            self.by_source.setdefault(relation.source_service_id, []).append(relation)
        self.all = relations
        self.networks = {
            n.service_id: n
            for n in db.scalars(
                select(ServiceNetwork).where(ServiceNetwork.target_service_id.is_not(None))
            )
        }
        # 共用網路是唯讀投影，流向只跟隨類型預設
        self.shared_flow = (
            db.scalar(
                select(DependencyKind.default_flow).where(DependencyKind.code == "shared_network")
            )
            or "none"
        )


# 共用網路連線的標籤帶出 Compose 寫法的模式（service: 或 container:）
def _shared_label(network: ServiceNetwork) -> str:
    return f"共用網路（{network.mode}:）"


# 載入所有設備（含類型），供各種圖查詢。
def _devices(db: Session) -> dict[int, Device]:
    rows = db.scalars(
        select(Device).options(selectinload(Device.type).selectinload(DeviceType.category))
    )
    return {d.id: d for d in rows}


# 主機架構圖：實體主機 → VM／LXC → 服務。納入有服務的設備與非實體設備（VM、LXC、VPS），
# 再補上它們「安裝於」的上層；硬碟等元件既無服務也非虛擬設備，不會出現。
def _hosts(db: Session, b: _Builder) -> None:
    devices = _devices(db)
    services = db.scalars(select(Service).order_by(Service.name)).all()
    seeds = {s.host_device_id for s in services} | {
        d.id for d in devices.values() if not d.type.is_physical
    }
    for device_id in seeds:
        current = devices[device_id]
        b.device(current)
        seen = {current.id}
        while current.installed_in_id and current.installed_in_id not in seen:
            parent = devices[current.installed_in_id]
            b.edge(b.device(parent), b.device(current), "安裝於")
            seen.add(parent.id)
            current = parent
    for service in services:
        b.edge(b.device(devices[service.host_device_id]), b.service(service))


# 存取路徑圖：網址 →（橘雲 Proxy）→ Tunnel → Nginx 站台 → Location → 服務 → 主機，與服務摘要、追蹤共用解析。
# 轉送途中的 Proxy、Tunnel、站台、Location 以「路徑 ID（＋Location ID）」各建分支節點並連回同一實體詳情，
# 共用的 Tunnel 或站台就不會把不同入口的分支交叉串起來；網址、服務與主機是終點，可共用。
# Connector 以 deployment 連線標示 Tunnel 部署在哪些主機，不當成依序經過的節點。
# 沒有綁服務時停在已知位址（Location upstream、Tunnel 或直接連線的內部位址）；待確認紀錄不是路徑，不畫入。
def _exposure(db: Session, b: _Builder, include_dependencies: bool) -> None:
    ctx = _Context(_Relations(db), networking.load_nodes(db), include_dependencies)
    scope_labels = {"internal": "內網", "external": "外網"}
    routes = sorted(load_routes(db), key=lambda r: (route_url(r), r.id))
    for route in routes:
        branch = f"route:{route.id}"
        previous = b.node(
            GraphNode(
                id=f"endpoint:{route.endpoint_id}",
                kind="url",
                label=route_url(route),
                link=f"/access/{route.endpoint_id}",
            )
        )
        label: str | None = scope_labels[route.scope] + (
            "・Access" if route.access_protected else ""
        )

        def step(node: GraphNode) -> str:
            nonlocal previous, label
            node_id = b.node(node)
            b.edge(previous, node_id, label)
            previous, label = node_id, None
            return node_id

        if route.cf_proxy == "proxied":
            step(
                GraphNode(
                    id=f"{branch}:proxy",
                    kind="proxy",
                    label="Cloudflare Proxy",
                    sublabel="橘雲",
                    link=f"/access/{route.endpoint_id}",
                )
            )
        if route.tunnel is not None:
            tunnel_id = step(
                GraphNode(
                    id=f"{branch}:tunnel",
                    kind="tunnel",
                    label=route.tunnel.name,
                    sublabel="Tunnel",
                    link=f"/tunnels/{route.tunnel.id}",
                )
            )
            for connector in route.tunnel.connectors:
                b.edge(tunnel_id, b.device(connector.device), "Connector", kind="deployment")
        if route.nginx_site is None:
            if route.service is not None:
                _arrive(db, b, ctx, previous, label, route.service, route.service_port)
            elif route.internal_address:
                step(_address_node(f"{branch}:address", route.internal_address, route))
            continue
        site = route.nginx_site
        site_id = step(
            GraphNode(
                id=f"{branch}:site",
                kind="nginx_site",
                label=site.server_name,
                sublabel=f"Nginx :{site.listen_port}",
                link=f"/nginx-sites/{site.id}",
            )
        )
        for target in route_targets(route):
            location = target.location
            if location is None:
                continue
            location_id = b.node(
                GraphNode(
                    id=f"{branch}:location:{location.id}",
                    kind="location",
                    label=location.path,
                    sublabel=target.url,
                    link=f"/nginx-sites/{site.id}",
                )
            )
            b.edge(site_id, location_id)
            if target.service is not None:
                _arrive(db, b, ctx, location_id, None, target.service, location.service_port)
            elif location.upstream:
                address = b.node(
                    _address_node(
                        f"{branch}:location:{location.id}:address", location.upstream, route
                    )
                )
                b.edge(location_id, address)


class _Context:
    """存取圖延伸到服務層所需的資料：關聯、網路快照（推導發布者）與是否顯示一般依賴。"""

    def __init__(self, relations: _Relations, nodes: dict, include_dependencies: bool) -> None:
        self.relations = relations
        self.nodes = nodes
        self.include_dependencies = include_dependencies


# 路徑抵達服務：指定的目標埠由共用網路的發布者發布時，先到發布者再以「發布」連到實際監聽的服務，
# 只連這個埠的使用者，不把同網路的其他服務拉進來；否則直接連到服務。之後沿已登記的關聯往下延伸。
def _arrive(
    db: Session,
    b: _Builder,
    ctx: _Context,
    previous: str,
    label: str | None,
    service: Service,
    port: ServicePort | None,
) -> None:
    publisher_id = networking.publisher_of(ctx.nodes, service.id)
    if port is not None and publisher_id != service.id:
        publisher = db.get(Service, publisher_id)
        publisher_node = b.service(publisher)
        b.edge(previous, publisher_node, label)
        b.edge(publisher_node, b.device(publisher.host))
        service_node = b.service(service)
        b.edge(
            publisher_node,
            service_node,
            f"發布 {_port_name(port)}",
            "publish",
            key=f"publish:{publisher_id}:{port.id}",
        )
    else:
        service_node = b.service(service)
        b.edge(previous, service_node, _into_service(label, port))
    b.edge(service_node, b.device(service.host))
    _follow(b, ctx, service, set())


# 從服務沿已登記的方向延伸：代理轉發一律顯示；一般依賴、採集、閘道與共用網路只在開啟「顯示服務依賴」時顯示。
# seen 記錄這條延伸已走過的服務，環狀關聯不會無限展開。延伸只是顯示，不改寫任何服務的存取摘要。
def _follow(b: _Builder, ctx: _Context, service: Service, seen: set[int]) -> None:
    if service.id in seen:
        return
    seen.add(service.id)
    source = f"service:{service.id}"
    for relation in ctx.relations.by_source.get(service.id, []):
        kind = _relation_kind(relation)
        if kind != "proxy" and not ctx.include_dependencies:
            continue
        target = relation.target
        b.edge(source, b.service(target), _relation_label(relation), kind, key=f"dep:{relation.id}")
        b.edge(f"service:{target.id}", b.device(target.host))
        _follow(b, ctx, target, seen)
    network = ctx.relations.networks.get(service.id)
    if network is not None and ctx.include_dependencies:
        target = network.target
        b.edge(
            source,
            b.service(target),
            _shared_label(network),
            "shared_network",
            key=f"net:{service.id}",
        )
        b.edge(f"service:{target.id}", b.device(target.host))
        _follow(b, ctx, target, seen)


# 服務依賴圖：所有服務（含沒有關聯者）以執行主機區分同名節點，依來源到目標畫已登記的關聯，
# 同一對服務的多筆關聯各自一條；共用網路由 Docker 設定投影。只列登記的關係，不推斷可達性或流量。
# 每條連線另帶有效資料流向（覆寫優先、否則類型預設），方向切換與重新排版由前端處理，不交換起訖。
def _dependency_graph(db: Session, b: _Builder) -> None:
    relations = _Relations(db)
    services = db.scalars(
        select(Service).options(selectinload(Service.host)).order_by(Service.name, Service.id)
    ).all()
    for service in services:
        b.service(service, by_host=True)
    for relation in relations.all:
        b.edge(
            f"service:{relation.source_service_id}",
            f"service:{relation.target_service_id}",
            _relation_label(relation),
            _relation_kind(relation),
            key=f"dep:{relation.id}",
            flow=relation.effective_flow,
        )
    for user_id, network in relations.networks.items():
        b.edge(
            f"service:{user_id}",
            f"service:{network.target_service_id}",
            _shared_label(network),
            "shared_network",
            key=f"net:{user_id}",
            flow=relations.shared_flow,
        )


# 未綁服務時的終點：只顯示已知位址，不猜測服務；連到所屬網址的詳細頁
def _address_node(node_id: str, address: str, route: AccessRoute) -> GraphNode:
    return GraphNode(
        id=node_id,
        kind="address",
        label=address,
        sublabel="未關聯服務",
        link=f"/access/{route.endpoint_id}",
    )


# 供電圖：UPS → 以其為供電來源的設備。
def _power(db: Session, b: _Builder) -> None:
    devices = _devices(db)
    for device in devices.values():
        if device.power_source_id:
            b.edge(b.device(devices[device.power_source_id]), b.device(device), "供電")


# 網段配置圖：每個分區一個節點，附使用量；點擊前往篩選後的 IP 總覽。
def _zones(db: Session, b: _Builder) -> None:
    for network in db.scalars(select(Network).order_by(Network.id)):
        used = set(
            db.scalars(select(IpAssignment.ip_int).where(IpAssignment.network_id == network.id))
        )
        for zone in network.zones:
            total = zone.end_int - zone.start_int + 1
            count = sum(1 for i in used if zone.start_int <= i <= zone.end_int)
            b.node(
                GraphNode(
                    id=f"zone:{zone.id}",
                    kind="zone",
                    label=f"{zone.name} {addressing.zone_range_label(zone)}",
                    sublabel=f"{count} / {total}",
                    group=network.name,
                    link=f"/ip-overview?network={network.id}&zone={zone.id}",
                )
            )


# 實體接線拓樸：「連接到」的設備 → 網卡所屬設備，標籤為連接埠與連線方式；沒有任何接線的設備另外列出。
def _wiring(db: Session, b: _Builder) -> list[Ref]:
    devices = _devices(db)
    interfaces = db.scalars(select(Interface)).all()
    wired: set[int] = set()
    for interface in interfaces:
        if interface.connected_to_id is None:
            continue
        label = CONNECTION_LABELS[interface.connection_type]
        if interface.port:
            label = f"{interface.port}・{label}"
        b.edge(
            b.device(devices[interface.connected_to_id]),
            b.device(devices[interface.device_id]),
            label,
        )
        wired |= {interface.device_id, interface.connected_to_id}
    with_nics = {i.device_id for i in interfaces}
    return [
        Ref(id=d.id, name=d.name)
        for d in sorted(devices.values(), key=lambda d: d.name)
        if d.id in with_nics and d.id not in wired and d.status not in INACTIVE_STATUSES
    ]


# 依目前資料即時產生指定種類的關聯圖；預設隱藏已淘汰／已轉出設備與其下游節點。
@router.get("/{kind}", response_model=GraphOut)
# include_dependencies 只影響存取圖：是否沿服務關聯顯示一般依賴、採集、閘道與共用網路（代理轉發一律顯示）。
def graph(
    kind: GraphKind,
    db: DbSession,
    include_retired: bool = False,
    include_dependencies: bool = False,
) -> GraphOut:
    b = _Builder()
    unwired = None
    if kind == "hosts":
        _hosts(db, b)
    elif kind == "exposure":
        _exposure(db, b, include_dependencies)
    elif kind == "dependencies":
        _dependency_graph(db, b)
    elif kind == "power":
        _power(db, b)
    elif kind == "zones":
        _zones(db, b)
    else:
        unwired = _wiring(db, b)
    return b.build(kind, include_retired, unwired)
