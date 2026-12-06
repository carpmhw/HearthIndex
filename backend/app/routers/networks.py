import ipaddress
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.errors import AppError
from app.models import DeviceType, Interface, IpAssignment, Network, NetworkZone
from app.schemas import IpAssignmentIn, IpAssignmentOut, OptionalLongText, ip_assignment_out
from app.services import addressing

router = APIRouter(tags=["networks"])
DbSession = Annotated[Session, Depends(get_db)]


class NetworkIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    cidr: str = Field(min_length=1, max_length=18)
    notes: OptionalLongText = None


class ZoneIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    start_ip: str
    end_ip: str
    device_type_ids: list[int] = []


class ZoneOut(BaseModel):
    id: int
    network_id: int
    name: str
    start_ip: str
    end_ip: str
    range_label: str
    device_type_ids: list[int]
    device_type_names: list[str]
    size: int
    used: int


class NetworkOut(BaseModel):
    id: int
    name: str
    cidr: str
    notes: str | None
    zones: list[ZoneOut]
    assignment_count: int


class IpCheck(BaseModel):
    valid: bool
    network_id: int | None
    network_name: str | None
    zone_name: str | None
    conflict: dict | None


class IpSuggestion(BaseModel):
    ip: str
    network_id: int
    zone_id: int
    zone_name: str


# 網段輸出：附上各分區的大小與已用數，管理頁與 IP 建議前端共用。
# 分區依起始 IP 排序（同類型多段時即建議 IP 的使用順序）；在輸出排序而非靠關聯載入順序，
# 新增或修改後同一請求的回應才會是正確順序。
def _network_out(db: Session, network: Network) -> NetworkOut:
    used_ints = list(
        db.scalars(select(IpAssignment.ip_int).where(IpAssignment.network_id == network.id))
    )
    zones = [
        ZoneOut(
            id=z.id,
            network_id=network.id,
            name=z.name,
            start_ip=str(ipaddress.IPv4Address(z.start_int)),
            end_ip=str(ipaddress.IPv4Address(z.end_int)),
            range_label=addressing.zone_range_label(z),
            device_type_ids=[t.id for t in z.device_types],
            device_type_names=[t.name for t in z.device_types],
            size=z.end_int - z.start_int + 1,
            used=sum(1 for i in used_ints if z.start_int <= i <= z.end_int),
        )
        for z in sorted(network.zones, key=lambda z: z.start_int)
    ]
    return NetworkOut(
        id=network.id,
        name=network.name,
        cidr=network.cidr,
        notes=network.notes,
        zones=zones,
        assignment_count=len(used_ints),
    )


# 驗證 CIDR：主機位元必須為 0（錯誤時提示正確寫法）、至少 /30，且不得與其他網段重疊。
# 系統一律排除網路與廣播位址，/31、/32 因此沒有可用位址；不實作 RFC 3021 的例外，直接擋下。
def _validate_cidr(db: Session, cidr: str, exclude_id: int | None) -> ipaddress.IPv4Network:
    try:
        net = ipaddress.IPv4Network(cidr.strip())
    except ValueError:
        try:
            suggestion = ipaddress.IPv4Network(cidr.strip(), strict=False)
        except ValueError:
            raise AppError(422, "invalid_cidr", "CIDR 格式不正確", field="cidr") from None
        raise AppError(
            422, "invalid_cidr", f"主機位元須為 0，請改為 {suggestion}", field="cidr"
        ) from None
    if net.prefixlen > 30:
        raise AppError(
            422, "network_too_small", "網段至少需要 /30，/31、/32 沒有可配置的位址", field="cidr"
        )
    for other in db.scalars(select(Network).where(Network.id != (exclude_id or 0))):
        if net.overlaps(addressing.network_of(other)):
            raise AppError(409, "network_overlap", f"與網段「{other.name}」重疊", field="cidr")
    return net


# 名稱唯一性衝突轉成 409。
def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_name", "網段名稱已存在", field="name") from None


@router.get("/networks", response_model=list[NetworkOut])
def list_networks(db: DbSession) -> list[NetworkOut]:
    return [_network_out(db, n) for n in db.scalars(select(Network).order_by(Network.id))]


@router.post("/networks", response_model=NetworkOut, status_code=201)
def create_network(body: NetworkIn, db: DbSession) -> NetworkOut:
    net = _validate_cidr(db, body.cidr, None)
    network = Network(name=body.name, cidr=str(net), notes=body.notes)
    db.add(network)
    _commit_unique(db)
    return _network_out(db, network)


# 修改 CIDR 時，既有分區與 IP 配置都必須仍在新網段內，否則拒絕。
@router.put("/networks/{network_id}", response_model=NetworkOut)
def update_network(network_id: int, body: NetworkIn, db: DbSession) -> NetworkOut:
    network = get_or_404(db, Network, network_id, "網段")
    net = _validate_cidr(db, body.cidr, network_id)
    inside = [
        addressing.ip_in_network_hosts(ipaddress.IPv4Address(z.start_int), net)
        and addressing.ip_in_network_hosts(ipaddress.IPv4Address(z.end_int), net)
        for z in network.zones
    ]
    assignments = db.scalars(select(IpAssignment).where(IpAssignment.network_id == network_id))
    inside += [
        addressing.ip_in_network_hosts(ipaddress.IPv4Address(a.ip_int), net) for a in assignments
    ]
    if not all(inside):
        raise AppError(
            422, "cidr_excludes_existing", "新網段未涵蓋既有分區或 IP 配置", field="cidr"
        )
    network.name = body.name
    network.cidr = str(net)
    network.notes = body.notes
    _commit_unique(db)
    return _network_out(db, network)


# 仍有 IP 配置的網段不能刪除；分區會一併刪除。
@router.delete("/networks/{network_id}", status_code=204)
def delete_network(network_id: int, db: DbSession) -> None:
    network = get_or_404(db, Network, network_id, "網段")
    count = db.scalar(
        select(func.count()).select_from(IpAssignment).where(IpAssignment.network_id == network_id)
    )
    if count:
        raise AppError(409, "network_in_use", f"網段仍有 {count} 筆 IP 配置，無法刪除")
    db.delete(network)
    db.commit()


# 驗證分區：範圍在網段主機位址內、起不大於迄、不與同網段其他分區重疊。
# 同一類型可對應多個分區（不連續的範圍），建議 IP 時依起始 IP 依序使用。
def _apply_zone(db: Session, zone: NetworkZone, network: Network, body: ZoneIn) -> None:
    net = addressing.network_of(network)
    start = addressing.parse_ip(body.start_ip, "start_ip")
    end = addressing.parse_ip(body.end_ip, "end_ip")
    if not addressing.ip_in_network_hosts(start, net):
        raise AppError(422, "zone_outside_network", "起始 IP 不在網段內", field="start_ip")
    if not addressing.ip_in_network_hosts(end, net):
        raise AppError(422, "zone_outside_network", "結束 IP 不在網段內", field="end_ip")
    if int(start) > int(end):
        raise AppError(422, "invalid_zone_range", "起始 IP 不可大於結束 IP", field="end_ip")
    types = [db.get(DeviceType, i) for i in body.device_type_ids]
    if any(t is None for t in types):
        raise AppError(422, "invalid_type", "類型不存在", field="device_type_ids")
    for other in network.zones:
        if other is zone:
            continue
        if int(start) <= other.end_int and other.start_int <= int(end):
            raise AppError(409, "zone_overlap", f"與分區「{other.name}」重疊", field="start_ip")
    zone.name = body.name
    zone.start_int = int(start)
    zone.end_int = int(end)
    zone.device_types = types


@router.post("/networks/{network_id}/zones", response_model=NetworkOut, status_code=201)
def create_zone(network_id: int, body: ZoneIn, db: DbSession) -> NetworkOut:
    network = get_or_404(db, Network, network_id, "網段")
    zone = NetworkZone(network_id=network_id)
    _apply_zone(db, zone, network, body)
    network.zones.append(zone)
    db.commit()
    return _network_out(db, network)


@router.put("/zones/{zone_id}", response_model=NetworkOut)
def update_zone(zone_id: int, body: ZoneIn, db: DbSession) -> NetworkOut:
    zone = get_or_404(db, NetworkZone, zone_id, "分區")
    _apply_zone(db, zone, zone.network, body)
    db.commit()
    return _network_out(db, zone.network)


@router.delete("/zones/{zone_id}", status_code=204)
def delete_zone(zone_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, NetworkZone, zone_id, "分區"))
    db.commit()


# 解析 IP 並決定網段：指定網段時須包含此 IP，未指定時自動歸入包含它的網段。
def _resolve(db: Session, body: IpAssignmentIn) -> tuple[Network, ipaddress.IPv4Address]:
    ip = addressing.parse_ip(body.ip)
    if body.network_id is not None:
        network = db.get(Network, body.network_id)
        if network is None:
            raise AppError(422, "invalid_network", "網段不存在", field="network_id")
        if not addressing.ip_in_network_hosts(ip, addressing.network_of(network)):
            raise AppError(
                422, "ip_outside_network", f"IP 不在網段 {network.cidr} 的可用範圍內", field="ip"
            )
        return network, ip
    network = addressing.find_network_for_ip(db, ip)
    if network is None:
        raise AppError(422, "ip_outside_network", "沒有任何網段包含此 IP", field="ip")
    return network, ip


# 寫入 IP 配置：同網段 IP 唯一、同網卡同網段只能一筆。
def _apply_assignment(
    db: Session, assignment: IpAssignment, interface: Interface, body: IpAssignmentIn
) -> None:
    network, ip = _resolve(db, body)
    addressing.ensure_ip_available(db, network.id, int(ip), assignment.id)
    duplicate = db.scalar(
        select(IpAssignment).where(
            IpAssignment.interface_id == interface.id,
            IpAssignment.network_id == network.id,
            IpAssignment.id != (assignment.id or 0),
        )
    )
    if duplicate:
        raise AppError(
            409, "interface_has_ip", f"此網卡在「{network.name}」已有 IP 配置", field="ip"
        )
    assignment.network = network
    assignment.ip = str(ip)
    assignment.ip_int = int(ip)
    assignment.kind = body.kind
    assignment.notes = body.notes


# 前端輸入 IP 時的即時檢查：所屬網段、分區與是否已被使用。
@router.get("/ip-assignments/check", response_model=IpCheck)
def check_ip(db: DbSession, ip: str, exclude_id: int | None = None) -> IpCheck:
    try:
        parsed = addressing.parse_ip(ip)
    except AppError:
        return IpCheck(
            valid=False, network_id=None, network_name=None, zone_name=None, conflict=None
        )
    network = addressing.find_network_for_ip(db, parsed)
    if network is None:
        return IpCheck(
            valid=True, network_id=None, network_name=None, zone_name=None, conflict=None
        )
    zone = addressing.zone_containing(network, int(parsed))
    return IpCheck(
        valid=True,
        network_id=network.id,
        network_name=network.name,
        zone_name=zone.name if zone else None,
        conflict=addressing.ip_conflict(db, network.id, int(parsed), exclude_id),
    )


# 依設備類型建議下一個可用 IP：依序使用該類型的所有對應分區；可直接指定分區。只有一個網段時自動使用它。
@router.get("/ip-suggestions", response_model=IpSuggestion)
def suggest_ip(
    db: DbSession,
    type_id: int | None = None,
    network_id: int | None = None,
    zone_id: int | None = None,
) -> IpSuggestion:
    if zone_id is not None:
        zones = [get_or_404(db, NetworkZone, zone_id, "分區")]
    else:
        if network_id is None:
            networks = db.scalars(select(Network)).all()
            if len(networks) != 1:
                raise AppError(422, "network_required", "請指定網段", field="network_id")
            network = networks[0]
        else:
            network = get_or_404(db, Network, network_id, "網段")
        zones = addressing.zones_for_type(network, type_id) if type_id is not None else []
        if not zones:
            raise AppError(422, "zone_required", "此類型沒有對應分區，請指定分區", field="zone_id")
    ip, zone = addressing.suggest_ip(db, zones)
    return IpSuggestion(ip=ip, network_id=zone.network_id, zone_id=zone.id, zone_name=zone.name)


@router.post(
    "/interfaces/{interface_id}/ip-assignments", response_model=IpAssignmentOut, status_code=201
)
def create_assignment(interface_id: int, body: IpAssignmentIn, db: DbSession) -> IpAssignmentOut:
    interface = get_or_404(db, Interface, interface_id, "網卡")
    assignment = IpAssignment(interface_id=interface.id)
    _apply_assignment(db, assignment, interface, body)
    db.add(assignment)
    db.commit()
    return ip_assignment_out(assignment)


@router.put("/ip-assignments/{assignment_id}", response_model=IpAssignmentOut)
def update_assignment(assignment_id: int, body: IpAssignmentIn, db: DbSession) -> IpAssignmentOut:
    assignment = get_or_404(db, IpAssignment, assignment_id, "IP 配置")
    _apply_assignment(db, assignment, assignment.interface, body)
    db.commit()
    return ip_assignment_out(assignment)


@router.delete("/ip-assignments/{assignment_id}", status_code=204)
def delete_assignment(assignment_id: int, db: DbSession) -> None:
    db.delete(get_or_404(db, IpAssignment, assignment_id, "IP 配置"))
    db.commit()
