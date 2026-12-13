"""Docker 網路模式的驗證與發布者推導：只記錄設定，不讀 Compose、不操作容器，也不由名稱猜 VPN。

共用網路（service:／container:）時，主機埠實際由提供網路的一端發布；映射仍登記在使用的服務上，
查詢時沿共用鏈找到最終發布者再反向分組，避免同一映射登記兩次。
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.errors import AppError
from app.models import Service, ServiceNetwork

SHARED_MODES = ("service", "container")


@dataclass
class PortDraft:
    host_port: int | None
    container_port: int | None
    transport: str


@dataclass
class Node:
    """驗證用的服務快照；正在儲存的服務以送出的值取代資料庫中的值。"""

    id: int | None
    name: str
    host_id: int
    deploy: str
    mode: str | None
    target_id: int | None
    ports: list[PortDraft] = field(default_factory=list)


def _text(port: PortDraft) -> str:
    if port.host_port is None:
        base = f"容器 {port.container_port}"
    elif port.container_port is None:
        base = str(port.host_port)
    else:
        base = f"{port.host_port}→{port.container_port}"
    return base if port.transport == "unspecified" else f"{base}/{port.transport.upper()}"


# 沿共用鏈找最終發布者；遇到不存在的對象或循環時停在目前節點（循環由呼叫端另外拒絕）
def publisher_of(nodes: dict, key) -> object:
    seen = {key}
    current = key
    while nodes[current].mode in SHARED_MODES and nodes[current].target_id in nodes:
        nxt = nodes[current].target_id
        if nxt in seen:
            return current
        seen.add(nxt)
        current = nxt
    return current


# 載入所有服務的網路設定與映射，組成驗證與推導用的快照
def load_nodes(db: Session) -> dict:
    services = db.scalars(
        select(Service).options(selectinload(Service.network), selectinload(Service.ports))
    ).all()
    return {
        s.id: Node(
            id=s.id,
            name=s.name,
            host_id=s.host_device_id,
            deploy=s.deploy_method,
            mode=s.network.mode if s.network else None,
            target_id=s.network.target_service_id if s.network else None,
            ports=[PortDraft(p.host_port, p.container_port, p.transport) for p in s.ports],
        )
        for s in services
    }


# 驗證正在儲存的服務（draft，新服務 id 為 None）的網路設定，並檢查對其他服務的連帶影響。
# 自身欄位錯誤回 422 並標出欄位；會讓共用此服務的其他服務失效、或使其映射不相容時回 409 列出需調整的服務；
# 同一發布者重複使用相同傳輸協定的主機埠回 409。全部在修改任何物件前完成，失敗時不會部分儲存。
def validate(db: Session, draft: Node, network_name: str | None) -> None:
    mode = draft.mode
    if draft.deploy != "docker" and (mode or network_name or draft.target_id):
        raise AppError(
            422, "network_not_applicable", "非 Docker 服務沒有網路模式", field="network_mode"
        )
    if mode == "custom" and not network_name:
        raise AppError(422, "network_field_required", "自訂網路需填網路名稱", field="network_name")
    if mode != "custom" and network_name:
        raise AppError(
            422, "network_field_not_applicable", "只有自訂網路需要網路名稱", field="network_name"
        )
    if mode in SHARED_MODES and draft.target_id is None:
        raise AppError(
            422, "network_field_required", "共用網路需選擇共用的服務", field="network_target_id"
        )
    if mode not in SHARED_MODES and draft.target_id is not None:
        raise AppError(
            422,
            "network_field_not_applicable",
            "只有共用網路需要選擇服務",
            field="network_target_id",
        )

    nodes = load_nodes(db)
    key = draft.id if draft.id is not None else "draft"
    nodes[key] = draft

    if mode in SHARED_MODES:
        target = nodes.get(draft.target_id)
        if draft.target_id == draft.id or target is None:
            message = "不能共用自己的網路" if target is not None else "共用的服務不存在"
            raise AppError(422, "invalid_network_target", message, field="network_target_id")
        if target.host_id != draft.host_id:
            raise AppError(
                422,
                "invalid_network_target",
                "共用網路的服務須在同一台主機",
                field="network_target_id",
            )
        if target.deploy != "docker" or target.mode == "none":
            raise AppError(
                422,
                "invalid_network_target",
                "共用的服務須是有網路的 Docker 服務",
                field="network_target_id",
            )
        if _loops(nodes, key):
            raise AppError(
                422, "invalid_network_target", "共用網路形成循環", field="network_target_id"
            )

    # 直接共用此服務網路的其他服務：此服務的主機、部署或網路改變後必須仍可共用
    if draft.id is not None:
        broken = [
            n
            for n in nodes.values()
            if n is not draft
            and n.mode in SHARED_MODES
            and n.target_id == draft.id
            and (n.host_id != draft.host_id or draft.deploy != "docker" or mode == "none")
        ]
        if broken:
            names = "、".join(n.name for n in broken)
            raise AppError(
                409,
                "network_shared",
                f"仍有服務共用此服務的網路，需先調整：{names}",
                conflicts=[{"kind": "共用網路", "id": n.id, "name": n.name} for n in broken],
            )

    # 依最終發布者的模式檢查映射：Host 直接使用主機埠、不提供轉換；None 沒有主機發布
    publisher = publisher_of(nodes, key)
    group = [k for k in nodes if publisher_of(nodes, k) == publisher]
    effective = nodes[publisher].mode
    for k in group:
        node = nodes[k]
        for i, port in enumerate(node.ports):
            problem = None
            if effective == "host" and port.container_port is not None:
                problem = ("container_port", "Host 網路直接使用主機埠，不提供埠轉換")
            elif effective == "none" and port.host_port is not None:
                problem = ("host_port", "None 網路沒有主機埠發布")
            if problem is None:
                continue
            if node is draft:
                raise AppError(
                    422, "port_network_mismatch", problem[1], field=f"ports.{i}.{problem[0]}"
                )
            raise AppError(
                409,
                "network_ports_affected",
                f"{problem[1]}，需先調整 {node.name} 的 {_text(port)}",
                conflicts=[{"kind": "服務", "id": node.id, "name": node.name}],
            )

    # 同一發布者的主機埠＋傳輸協定唯一（同服務內的重複已由服務寫入檢查）。
    # 先以其他服務的埠比對送出的埠，錯誤可標在欄位上；再整組檢查，涵蓋此服務帶著使用方改接到其他發布者的情況
    owners: dict[tuple, Node] = {}
    for k in group:
        node = nodes[k]
        if node is draft:
            continue
        for port in node.ports:
            if port.host_port is not None:
                owners.setdefault((port.host_port, port.transport), node)
    for i, port in enumerate(draft.ports):
        if port.host_port is None:
            continue
        owner = owners.get((port.host_port, port.transport))
        if owner is not None:
            raise AppError(
                409,
                "duplicate_published_port",
                f"同一發布者已有相同傳輸協定的主機埠（{owner.name}）",
                field=f"ports.{i}.host_port",
                conflicts=[{"kind": "服務", "id": owner.id, "name": owner.name}],
            )
    seen: dict[tuple, Node] = {}
    for k in group:
        node = nodes[k]
        for port in node.ports:
            if port.host_port is None:
                continue
            other = seen.setdefault((port.host_port, port.transport), node)
            if other is not node:
                raise AppError(
                    409,
                    "duplicate_published_port",
                    f"同一發布者有重複的主機埠：{other.name} 與 {node.name} 的 {_text(port)}",
                    conflicts=[{"kind": "服務", "id": n.id, "name": n.name} for n in (other, node)],
                )


# 從 key 沿共用鏈前進是否會回到已走過的節點
def _loops(nodes: dict, key) -> bool:
    seen = {key}
    current = key
    while nodes[current].mode in SHARED_MODES and nodes[current].target_id in nodes:
        current = nodes[current].target_id
        if current in seen:
            return True
        seen.add(current)
    return False


# 寫入服務的網路設定；未指定模式時刪除從屬資料列
def apply_network(service: Service, mode: str | None, name: str | None, target_id: int | None):
    if mode is None:
        service.network = None
        return
    network = service.network or ServiceNetwork()
    network.mode = mode
    network.name = name
    network.target_service_id = target_id
    service.network = network
