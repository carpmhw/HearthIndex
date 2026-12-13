from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.icons import DeviceIcon
from app.models import Device, DeviceType, Interface, IpAssignment, Network, Service, TunnelHostname
from app.schemas import Ref, device_icon
from app.services import addressing
from app.services.devices import INACTIVE_STATUSES
from app.services.nginx_routing import hostname_target

router = APIRouter(prefix="/graphs", tags=["graphs"])
DbSession = Annotated[Session, Depends(get_db)]

GraphKind = Literal["hosts", "exposure", "power", "zones", "wiring"]
NodeKind = Literal["device", "service", "nginx_site", "tunnel", "hostname", "url", "zone"]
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

    # 加入服務節點並回傳 id。
    def service(self, service: Service) -> str:
        node_id = f"service:{service.id}"
        port = f"Port {service.port}" if service.port else None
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
    def edge(self, source: str, target: str, label: str | None = None) -> None:
        self.edges.setdefault(
            (source, target), GraphEdge(source=source, target=target, label=label)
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


# 對外路徑圖：公開網址 → Tunnel → Nginx（若有）→ 服務 → 主機；直接開 Port 的服務為「網址 → 服務」。
# 服務與 Tunnel 路徑共用解析；手選服務與根路徑規則不一致時，連線標示「待核對」。
def _exposure(db: Session, b: _Builder) -> None:
    for record in db.scalars(select(TunnelHostname).order_by(TunnelHostname.hostname)):
        hostname = b.node(
            GraphNode(
                id=f"hostname:{record.id}",
                kind="hostname",
                label=record.hostname,
                sublabel="Access 保護" if record.access_protected else None,
                link=f"/tunnels/{record.tunnel_id}",
            )
        )
        tunnel = b.node(
            GraphNode(
                id=f"tunnel:{record.tunnel_id}",
                kind="tunnel",
                label=record.tunnel.name,
                sublabel="Tunnel",
                link=f"/tunnels/{record.tunnel_id}",
            )
        )
        b.edge(hostname, tunnel)
        previous = tunnel
        site = record.nginx_site
        if site is not None:
            site_id = b.node(
                GraphNode(
                    id=f"nginx_site:{site.id}",
                    kind="nginx_site",
                    label=site.server_name,
                    sublabel=f"Nginx :{site.listen_port}",
                    link=f"/nginx-sites/{site.id}",
                )
            )
            b.edge(previous, site_id)
            previous = site_id
        target = hostname_target(record)
        if target.service is not None:
            service_id = b.service(target.service)
            b.edge(previous, service_id, "待核對" if target.conflict else None)
            b.edge(service_id, b.device(target.service.host))
    direct = db.scalars(select(Service).where(Service.exposure == "direct_port"))
    for service in direct:
        if not service.direct_public_url:
            continue
        url = b.node(
            GraphNode(
                id=f"url:{service.id}",
                kind="url",
                label=service.direct_public_url,
                sublabel="直接開 Port",
                link=f"/services/{service.id}",
            )
        )
        service_id = b.service(service)
        b.edge(url, service_id)
        b.edge(service_id, b.device(service.host))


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
