from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.icons import DeviceIcon
from app.models import (
    AccessRoute,
    Device,
    DeviceType,
    Interface,
    IpAssignment,
    Network,
    Service,
    ServicePort,
)
from app.schemas import Ref, device_icon
from app.services import addressing
from app.services.access import load_routes, route_targets, route_url
from app.services.devices import INACTIVE_STATUSES

router = APIRouter(prefix="/graphs", tags=["graphs"])
DbSession = Annotated[Session, Depends(get_db)]

GraphKind = Literal["hosts", "exposure", "power", "zones", "wiring"]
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
    source: str
    target: str
    label: str | None = None
    # flow＝依序經過的轉送；deployment＝Tunnel 部署在哪些主機（Connector），不屬於轉送路徑
    kind: Literal["flow", "deployment"] = "flow"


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
        self.edges: dict[tuple[str, str], GraphEdge] = {}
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
    def service(self, service: Service) -> str:
        node_id = f"service:{service.id}"
        port = "Port " + "、".join(_port_text(p) for p in service.ports) if service.ports else None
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

    # 加入連線（同一對節點只保留一條）。
    def edge(
        self,
        source: str,
        target: str,
        label: str | None = None,
        kind: Literal["flow", "deployment"] = "flow",
    ) -> None:
        self.edges.setdefault(
            (source, target), GraphEdge(source=source, target=target, label=label, kind=kind)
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
                incoming = [s for (s, t) in self.edges if t == node_id]
                if incoming and all(s in removed for s in incoming):
                    removed.add(node_id)
                    changed = True
        return GraphOut(
            kind=kind,
            nodes=[n for i, n in self.nodes.items() if i not in removed],
            edges=[e for (s, t), e in self.edges.items() if s not in removed and t not in removed],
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


# 進入服務的連線標籤：沿用原本的範圍標籤，指定了目標埠時加上用途與埠，讓多埠服務看得出各入口打到哪個埠
def _into_service(label: str | None, port: ServicePort | None) -> str | None:
    if port is None:
        return label
    text = f"{port.purpose} {_port_text(port)}" if port.purpose else _port_text(port)
    return f"{label}・{text}" if label else text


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
def _exposure(db: Session, b: _Builder) -> None:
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
                service_id = b.service(route.service)
                b.edge(previous, service_id, _into_service(label, route.service_port))
                b.edge(service_id, b.device(route.service.host))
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
                service_id = b.service(target.service)
                b.edge(location_id, service_id, _into_service(None, location.service_port))
                b.edge(service_id, b.device(target.service.host))
            elif location.upstream:
                address = b.node(
                    _address_node(
                        f"{branch}:location:{location.id}:address", location.upstream, route
                    )
                )
                b.edge(location_id, address)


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
def graph(kind: GraphKind, db: DbSession, include_retired: bool = False) -> GraphOut:
    b = _Builder()
    unwired = None
    if kind == "hosts":
        _hosts(db, b)
    elif kind == "exposure":
        _exposure(db, b)
    elif kind == "power":
        _power(db, b)
    elif kind == "zones":
        _zones(db, b)
    else:
        unwired = _wiring(db, b)
    return b.build(kind, include_retired, unwired)
