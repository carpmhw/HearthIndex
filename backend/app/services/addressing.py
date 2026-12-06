"""MAC 與 IPv4 的正規化、檢查與 IP 建議；設備、網卡、匯入都共用這裡的規則。"""

import ipaddress
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import Device, Interface, IpAssignment, Network, NetworkZone

_MAC_SEPARATORS = re.compile(r"[\s:\-.]")
_MAC_HEX = re.compile(r"^[0-9A-F]{12}$")


# 接受冒號、連字號、句點分隔或無分隔、大小寫不拘的輸入，統一成大寫冒號格式；不合法時 422。
def normalize_mac(raw: str, field: str = "mac") -> str:
    compact = _MAC_SEPARATORS.sub("", raw).upper()
    if not _MAC_HEX.match(compact):
        raise AppError(422, "invalid_mac", f"MAC 格式不正確：{raw}", field=field)
    return ":".join(compact[i : i + 2] for i in range(0, 12, 2))


# 第二個十六進位字元為 2、6、A、E 代表私人（本機管理）MAC。
def is_private_mac(mac: str) -> bool:
    return mac[1] in "26AE"


# 查出佔用此 MAC 的網卡（排除自己），供 409 訊息與前端即時提示指出佔用者。
def mac_conflict(db: Session, mac: str, exclude_interface_id: int | None = None) -> dict | None:
    query = select(Interface).where(Interface.mac == mac)
    if exclude_interface_id is not None:
        query = query.where(Interface.id != exclude_interface_id)
    owner = db.scalar(query)
    if owner is None:
        return None
    return {
        "device_id": owner.device_id,
        "device_name": owner.device.name,
        "interface_id": owner.id,
        "interface_label": owner.label,
    }


# MAC 唯一性檢查：重複時 409 並指出佔用的設備。
def ensure_mac_available(db: Session, mac: str, exclude_interface_id: int | None = None) -> None:
    conflict = mac_conflict(db, mac, exclude_interface_id)
    if conflict:
        raise AppError(
            409,
            "mac_in_use",
            f"MAC 已被「{conflict['device_name']}」使用",
            field="mac",
            conflicts=[conflict],
        )


# 解析 IPv4 位址字串；不合法時 422。
def parse_ip(raw: str, field: str = "ip") -> ipaddress.IPv4Address:
    try:
        return ipaddress.IPv4Address(raw.strip())
    except ValueError:
        raise AppError(422, "invalid_ip", f"IP 格式不正確：{raw}", field=field) from None


# 網段物件轉成 ipaddress 網路，供範圍判斷。
def network_of(network: Network) -> ipaddress.IPv4Network:
    return ipaddress.IPv4Network(network.cidr)


# IP 必須是網段內的主機位址（不含網路位址與廣播位址）。
def ip_in_network_hosts(ip: ipaddress.IPv4Address, net: ipaddress.IPv4Network) -> bool:
    return ip in net and ip not in (net.network_address, net.broadcast_address)


# 找出包含此 IP 的網段；未指定網段時用來自動歸屬。
def find_network_for_ip(db: Session, ip: ipaddress.IPv4Address) -> Network | None:
    for network in db.scalars(select(Network)):
        if ip_in_network_hosts(ip, network_of(network)):
            return network
    return None


# 查出同網段中佔用此 IP 的配置（排除自己）。
def ip_conflict(
    db: Session, network_id: int, ip_int: int, exclude_assignment_id: int | None = None
) -> dict | None:
    query = select(IpAssignment).where(
        IpAssignment.network_id == network_id, IpAssignment.ip_int == ip_int
    )
    if exclude_assignment_id is not None:
        query = query.where(IpAssignment.id != exclude_assignment_id)
    owner = db.scalar(query)
    if owner is None:
        return None
    return {
        "device_id": owner.interface.device_id,
        "device_name": owner.interface.device.name,
        "interface_id": owner.interface_id,
        "assignment_id": owner.id,
    }


# IP 唯一性檢查：同網段重複時 409 並指出佔用的設備。
def ensure_ip_available(
    db: Session, network_id: int, ip_int: int, exclude_assignment_id: int | None = None
) -> None:
    conflict = ip_conflict(db, network_id, ip_int, exclude_assignment_id)
    if conflict:
        raise AppError(
            409,
            "ip_in_use",
            f"IP 已被「{conflict['device_name']}」使用",
            field="ip",
            conflicts=[conflict],
        )


# 以「.起–.迄」簡寫顯示分區範圍（/24 以下最常見的讀法）。
def zone_range_label(zone: NetworkZone) -> str:
    start = ipaddress.IPv4Address(zone.start_int)
    end = ipaddress.IPv4Address(zone.end_int)
    return f".{str(start).rsplit('.', 1)[1]}–.{str(end).rsplit('.', 1)[1]}"


# 找出網段中對應某設備類型的所有分區，依起始 IP 由小到大；同類型可有多段不連續範圍，
# 這個順序就是建議 IP 時的使用順序（不另設優先順序欄位）。
def zones_for_type(network: Network, type_id: int) -> list[NetworkZone]:
    zones = [z for z in network.zones if any(t.id == type_id for t in z.device_types)]
    return sorted(zones, key=lambda z: z.start_int)


# 找出包含此 IP 的分區。
def zone_containing(network: Network, ip_int: int) -> NetworkZone | None:
    for zone in network.zones:
        if zone.start_int <= ip_int <= zone.end_int:
            return zone
    return None


# 分區外提示：IP 不在任何分區，或不在設備類型任一對應分區時回傳提示文字（列出所有對應分區）；
# 允許保存，只做標示。
def zone_warning(assignment: IpAssignment, device: Device) -> str | None:
    network = assignment.network
    actual = zone_containing(network, assignment.ip_int)
    expected = zones_for_type(network, device.type_id)
    if expected and actual not in expected:
        labels = "、".join(f"{z.name} {zone_range_label(z)}" for z in expected)
        return f"不在建議分區（{labels}）"
    if actual is None:
        return "不在任何分區"
    return None


# 依序在傳入的分區中找第一個未使用的位址，回傳位址與所在分區；分區皆屬同一網段。
# 全部已滿時 409，不會跨到未傳入的分區。
def suggest_ip(db: Session, zones: list[NetworkZone]) -> tuple[str, NetworkZone]:
    used = set(
        db.scalars(
            select(IpAssignment.ip_int).where(IpAssignment.network_id == zones[0].network_id)
        )
    )
    for zone in zones:
        for candidate in range(zone.start_int, zone.end_int + 1):
            if candidate not in used:
                return str(ipaddress.IPv4Address(candidate)), zone
    names = "".join(f"「{z.name}」" for z in zones)
    raise AppError(409, "zone_full", f"分區{names}{'都' if len(zones) > 1 else ''}已滿")
