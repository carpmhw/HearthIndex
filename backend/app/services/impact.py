"""故障影響推演：假設一台設備、服務、站台或 Connector 停機，依登記的關係推算誰會受影響。

只讀本機紀錄，不探測也不寫入。方向一律由供應者追到使用者，與關聯圖的箭頭及資料流向無關。
先悲觀地走訪所有關係，再另外核對哪些網址還有沒被波及的路徑或 Connector，兩者分開呈現。
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import Literal, NamedTuple

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.errors import not_found
from app.models import AccessRoute, Device, NginxSite, ServiceDependency, Tunnel
from app.services.access import METHOD_LABELS, load_routes, route_targets, route_url
from app.services.devices import INACTIVE_STATUSES
from app.services.networking import SHARED_MODES, load_nodes

SourceKind = Literal["device", "service", "nginx", "connector"]
NodeKind = Literal["device", "service", "nginx", "connector", "tunnel", "endpoint"]
# direct＝與來源只隔一層結構關係；possible＝多層或一般依賴；monitoring＝只影響監控資料或告警
Level = Literal["direct", "possible", "monitoring"]
SCOPE_LABELS = {"internal": "內網", "external": "外網"}


class ImpactRef(BaseModel):
    kind: NodeKind
    id: int
    label: str
    # 區分同名對象：設備為類型，服務與站台為執行主機
    sublabel: str | None = None
    link: str


# 原因鏈的一步：對象，以及它因為哪種關係被前一步（第一步為來源）牽連
class ImpactStep(ImpactRef):
    reason: str


# 未受波及的候選，只代表登記上還有另一條路，不保證可用
class ImpactAlternative(BaseModel):
    kind: Literal["route", "connector"]
    id: int
    label: str
    reason: str
    link: str


class ImpactItem(ImpactRef):
    level: Level
    chain: list[ImpactStep]
    alternatives: list[ImpactAlternative]
    # 每一條受影響的路徑都有候選；只有部分路徑有候選時為 False，不能當成整體有備援
    covered: bool


class ImpactOut(BaseModel):
    source: ImpactRef
    items: list[ImpactItem]


Node = tuple[NodeKind, int]
# 同長度原因鏈的取捨順序：先依種類，再依 ID
_RANK = {
    k: i for i, k in enumerate(("device", "service", "nginx", "connector", "tunnel", "endpoint"))
}


# 使用者寄託在供應者裡面的關係：供應者已淘汰，裡面的東西就不可能還在運作。
# 供電與服務依賴不算，淘汰設備後常留下沒清的舊關聯，使用者多半早已改用別的
_HOSTED = {"安裝於", "部署於", "共用網路"}


# 觀察者只是看著對象：對象停機時它照常運作，只少了資料或發出告警
_OBSERVING = {"metrics_scrape", "health_check"}


class _Edge(NamedTuple):
    target: Node
    reason: str
    level: Level


# 一條存取路徑抵達的一個目標；key 相同（有效網址、範圍、服務）才互為替代
class _Branch(NamedTuple):
    key: tuple
    route: AccessRoute
    service: Node | None


class _World:
    """一次載入的登記關係：edges 會繼續擴散，hints 只提示不擴散。"""

    # 加入順序決定同一對節點以哪種關係為代表：結構關係在前，一般依賴最後。
    # 網址路徑要先知道哪些對象已排除才能判斷有效與否，另由 add_routes 載入。
    def __init__(self, db: Session) -> None:
        self.refs: dict[Node, ImpactRef] = {}
        self.edges: dict[Node, list[_Edge]] = defaultdict(list)
        self.hints: dict[Node, list[_Edge]] = defaultdict(list)
        self.connectors: dict[int, list[Node]] = {}
        # 每個網址的所有目標
        self.branches: dict[Node, list[_Branch]] = defaultdict(list)
        self.hosts: dict[Node, str] = {}

        devices = db.scalars(select(Device).options(selectinload(Device.type))).all()
        names = {d.id: d.name for d in devices}
        self.inactive: set[Node] = {
            ("device", d.id) for d in devices if d.status in INACTIVE_STATUSES
        }
        for d in devices:
            self._add("device", d.id, d.name, f"/devices/{d.id}", d.type.name)
            if d.power_source_id:
                self._edge(("device", d.power_source_id), ("device", d.id), "供電")
            if d.installed_in_id:
                self._edge(("device", d.installed_in_id), ("device", d.id), "安裝於")

        for s in load_nodes(db).values():
            self._add("service", s.id, s.name, f"/services/{s.id}", names[s.host_id])
            self._edge(("device", s.host_id), ("service", s.id), "部署於")
            if s.mode in SHARED_MODES and s.target_id is not None:
                self._edge(("service", s.target_id), ("service", s.id), "共用網路")

        for site in db.scalars(select(NginxSite).options(selectinload(NginxSite.locations))):
            node: Node = ("nginx", site.id)
            label = f"{site.server_name}:{site.listen_port}"
            host = names[site.host_device_id]
            self._add("nginx", site.id, label, f"/nginx-sites/{site.id}", host)
            self._edge(("device", site.host_device_id), node, "部署於")
            # 服務故障只讓這條規則失效，站台的其他網址照常，因此只提示、不擴散
            for location in site.locations:
                if location.service_id is not None:
                    reason = f"Location {location.path} 代理到此服務"
                    hint = _Edge(node, reason, "possible")
                    self.hints[("service", location.service_id)].append(hint)

        for t in db.scalars(select(Tunnel).options(selectinload(Tunnel.connectors))):
            self._add("tunnel", t.id, t.name, f"/tunnels/{t.id}")
            self.connectors[t.id] = [("connector", c.id) for c in t.connectors]
            for c in t.connectors:
                node = ("connector", c.id)
                self.hosts[node] = names[c.device_id]
                self._add(
                    "connector", c.id, f"{t.name}（{names[c.device_id]}）", f"/tunnels/{t.id}"
                )
                self._edge(("device", c.device_id), node, "部署於")
                self._edge(node, ("tunnel", t.id), "所屬通道")

        relations = select(ServiceDependency).options(joinedload(ServiceDependency.kind))
        for r in db.scalars(relations.order_by(ServiceDependency.id)):
            provider: Node = ("service", r.target_service_id)
            user: Node = ("service", r.source_service_id)
            if r.kind.code in _OBSERVING:
                self.hints[provider].append(_Edge(user, r.kind.name, "monitoring"))
            else:
                self._edge(provider, user, f"依賴：{r.kind.name}", "possible")

    # 登記一個對象的顯示資料。
    def _add(
        self, kind: NodeKind, id_: int, label: str, link: str, sublabel: str | None = None
    ) -> None:
        self.refs[(kind, id_)] = ImpactRef(
            kind=kind, id=id_, label=label, link=link, sublabel=sublabel
        )

    # 供應者停機會牽連使用者；預設為結構關係。
    def _edge(self, provider: Node, user: Node, reason: str, level: Level = "direct") -> None:
        self.edges[provider].append(_Edge(user, reason, level))

    # 網址依賴路徑上的通道、站台，以及由 Location 展開後實際抵達的每個服務。
    # 經過或抵達 dead 的分支在推演前就不通，不建立關係也不列入備援分組；
    # 只在顯示時過濾的話，備援仍會把它們算成缺口。
    def add_routes(self, db: Session, dead: set[Node]) -> None:
        for route in load_routes(db):
            if ("nginx", route.nginx_site_id) in dead:
                continue
            endpoint: Node = ("endpoint", route.endpoint_id)
            scope = SCOPE_LABELS[route.scope]
            targets = route_targets(route)
            branches = []
            for target in targets:
                if route.nginx_site_id and target.location is None and len(targets) > 1:
                    # 網址本身沒有對應規則，只有子路徑會抵達服務，不當成一個缺少備援的目標
                    continue
                if target.service is None:
                    # 不知道抵達哪個服務就無從比較，自成一組，不會與其他路徑互為替代
                    branches.append(_Branch((route.id, target.url), route, None))
                    continue
                service: Node = ("service", target.service.id)
                if service in dead:
                    continue
                location = f"經 Location {target.location.path} " if target.location else ""
                self._edge(service, endpoint, f"{scope}路徑{location}抵達此服務")
                branches.append(_Branch((target.url, route.scope, service), route, service))
            if not branches:
                continue
            self.branches[endpoint] += branches
            self._add("endpoint", route.endpoint_id, route_url(route), f"/access/{endpoint[1]}")
            if route.tunnel_id is not None:
                self._edge(("tunnel", route.tunnel_id), endpoint, f"{scope}路徑經此 Tunnel")
            if route.nginx_site_id is not None:
                self._edge(("nginx", route.nginx_site_id), endpoint, f"{scope}路徑經此站台")


# 由起點廣度優先走訪，回傳每個到達的對象與它的前一步；同層依種類與 ID 處理，結果不受登記順序影響。
# skip 的對象不進入也不經過；起點不受 skip 限制，且不列入結果。reasons 限定只走哪些關係。
def _spread(
    world: _World, starts: Iterable[Node], skip: set[Node], reasons: set[str] | None = None
) -> dict[Node, tuple[Node, _Edge]]:
    frontier = list(starts)
    seen = set(frontier) | skip
    reached: dict[Node, tuple[Node, _Edge]] = {}
    while frontier:
        found: dict[Node, tuple[Node, _Edge]] = {}
        for node in sorted(frontier, key=lambda n: (_RANK[n[0]], n[1])):
            for edge in world.edges[node]:
                if edge.target not in seen and (reasons is None or edge.reason in reasons):
                    seen.add(edge.target)
                    found[edge.target] = (node, edge)
        frontier = sorted(found, key=lambda n: (_RANK[n[0]], n[1]))
        reached |= {n: found[n] for n in frontier}
    return reached


# 依受影響的對象找出仍可能走得通的替代；down 為來源與所有受影響者，
# offline 為已淘汰／已轉出的設備與其內容，本來就不可用，不能當候選。
class _Backups:
    # 先算出每組（有效網址、範圍、服務）的候選，查詢時直接取用。
    def __init__(self, world: _World, down: set[Node], offline: set[Node]) -> None:
        self.world = world
        self.down = down
        self.offline = offline
        self.out = down | offline
        self.groups: dict[tuple, dict[tuple, ImpactAlternative]] = defaultdict(dict)
        for branches in world.branches.values():
            for branch in branches:
                self.groups[branch.key] |= self._candidates(branch)

    # 同一通道中未受波及的 Connector
    def connectors(self, tunnel_id: int) -> dict[tuple, ImpactAlternative]:
        return {
            node: ImpactAlternative(
                kind="connector",
                id=node[1],
                label=self.world.refs[node].label,
                reason=f"同一通道的另一個 Connector，部署於 {self.world.hosts[node]}，未受波及",
                link=self.world.refs[node].link,
            )
            for node in self.world.connectors[tunnel_id]
            if node not in self.out
        }

    # 一條路徑能提供的候選：站台或服務受波及就沒有；只有通道受波及時，候選是其餘 Connector；
    # 完全未受波及時，候選是這條路徑本身。
    def _candidates(self, branch: _Branch) -> dict[tuple, ImpactAlternative]:
        route = branch.route
        site: Node | None = ("nginx", route.nginx_site_id) if route.nginx_site_id else None
        if site in self.out or branch.service in self.out:
            return {}
        if route.tunnel_id is not None:
            alive = self.connectors(route.tunnel_id)
            if not alive or ("tunnel", route.tunnel_id) in self.down:
                return alive
        # 沒有登記服務的路徑自成一組，走到這裡代表沒有受影響，不會被查詢
        if branch.service is None:
            return {}
        refs = self.world.refs
        parts = [
            f"Tunnel {refs[('tunnel', route.tunnel_id)].label}" if route.tunnel_id else None,
            f"Nginx {refs[site].label}" if site else None,
        ]
        via = "・".join(p for p in parts if p) or METHOD_LABELS["direct"]
        label = f"{SCOPE_LABELS[route.scope]}・{via} → {refs[branch.service].label}"
        where = f"，站台部署於 {refs[site].sublabel}" if site else ""
        alternative = ImpactAlternative(
            kind="route",
            id=route.id,
            label=label,
            reason=f"相同網址與範圍、抵達同一服務的另一條路徑{where}，未受波及",
            link=f"/access/{route.endpoint_id}",
        )
        # 同一條路徑可抵達多個服務，逐一保留
        return {("route", route.id, branch.service): alternative}

    # 對象的候選，以及是否每條受影響的路徑都有候選
    def of(self, node: Node) -> tuple[list[ImpactAlternative], bool]:
        kind, id_ = node
        if kind == "tunnel":
            found = list(self.connectors(id_).values())
            return found, bool(found)
        if kind != "endpoint":
            return [], False
        # 只看受影響的路徑：經過的通道、站台或服務有任一個停機。
        # 查詢舊紀錄時會保留同主機的其他舊對象，它們本來就沒有候選，不算這次的缺口
        groups = [
            self.groups[b.key]
            for b in self.world.branches[node]
            if self.offline.isdisjoint({("nginx", b.route.nginx_site_id), b.service})
            and not self.down.isdisjoint(
                {("tunnel", b.route.tunnel_id), ("nginx", b.route.nginx_site_id), b.service}
            )
        ]
        merged = {key: alternative for group in groups for key, alternative in group.items()}
        return list(merged.values()), bool(groups) and all(groups)


# 推演單一來源停機的影響；來源不存在回 404。
# 已淘汰／已轉出的設備與其內容不列為受影響，也不經過；來源與它承載的對象例外，才能查詢舊設備。
def analyze(db: Session, kind: SourceKind, source_id: int) -> ImpactOut:
    world = _World(db)
    source: Node = (kind, source_id)
    if source not in world.refs:
        labels = {
            "device": "設備",
            "service": "服務",
            "nginx": "Nginx 站台",
            "connector": "Connector",
        }
        raise not_found(labels[kind])

    inactive = world.inactive - {source}
    offline = inactive | _spread(world, inactive, {source}, _HOSTED).keys()
    # 查詢舊紀錄時視同它所在的主機仍在運作，否則同主機的站台與服務會讓它的網址全部消失；
    # 只放寬路徑是否有效，同主機的其他對象仍屬 offline，不列入也不當候選
    dead = inactive - {d for d in inactive if source in _spread(world, [d], set(), _HOSTED)}
    world.add_routes(db, dead | _spread(world, dead, {source}, _HOSTED).keys())
    reached = _spread(world, [source], offline)
    # 走訪順序即「步數、種類、ID」的順序，前一步排得越前，原因鏈越短越優先
    order = {node: i for i, node in enumerate([source, *reached])}
    # 每個對象最後一步的原因。提示只能當最後一步：不改 reached，其他網址才不會沿提示擴散。
    # 站台的 Location 提示較短時取代部署原因；監控提示不取代實際依賴
    reasons = dict(reached)
    for node, position in order.items():
        for edge in world.hints[node]:
            if edge.target in offline or edge.target == source:
                continue
            current = reasons.get(edge.target)
            if current is None or (edge.target[0] == "nginx" and position < order[current[0]]):
                reasons[edge.target] = (node, edge)

    backups = _Backups(world, set(order), offline)
    items = []
    for node, (parent, edge) in reasons.items():
        steps = [ImpactStep(**world.refs[node].model_dump(), reason=edge.reason)]
        current = parent
        while current != source:
            previous, step = reached[current]
            steps.append(ImpactStep(**world.refs[current].model_dump(), reason=step.reason))
            current = previous
        level = edge.level if node not in reached or parent == source else "possible"
        alternatives, covered = backups.of(node)
        items.append(
            ImpactItem(
                **world.refs[node].model_dump(),
                level=level,
                chain=steps[::-1],
                alternatives=alternatives,
                covered=covered,
            )
        )
    return ImpactOut(source=world.refs[source], items=items)
