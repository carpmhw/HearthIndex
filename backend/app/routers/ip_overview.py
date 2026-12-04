import ipaddress
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db, get_or_404
from app.models import DiscoveredHost, IpAssignment, Network
from app.services import addressing

router = APIRouter(tags=["networks"])
DbSession = Annotated[Session, Depends(get_db)]

AddressStatus = Literal["anomaly", "assigned", "unregistered", "free"]


class AddressOut(BaseModel):
    ip: str
    zone_id: int | None
    zone_name: str | None
    status: AddressStatus
    device_id: int | None = None
    device_name: str | None = None
    interface_id: int | None = None
    discovered_id: int | None = None
    note: str | None = None


class ZoneStats(BaseModel):
    zone_id: int | None
    name: str
    range_label: str | None
    total: int
    assigned: int
    available: int


class NetworkOverviewOut(BaseModel):
    network_id: int
    name: str
    cidr: str
    addresses: list[AddressOut]
    zones: list[ZoneStats]


# 網段內每個主機位址的狀態，優先序：異常 > 已配置 > 未登記佔用 > 可用。
# 異常包含「已配置但觀測 IP 不符」與「被其他設備實際使用（觀測佔用）」兩種。
@router.get("/networks/{network_id}/overview", response_model=NetworkOverviewOut)
def network_overview(network_id: int, db: DbSession) -> NetworkOverviewOut:
    network = get_or_404(db, Network, network_id, "網段")
    net = addressing.network_of(network)
    assignments = db.scalars(
        select(IpAssignment).where(IpAssignment.network_id == network_id)
    ).all()
    by_int = {a.ip_int: a for a in assignments}
    observed_by: dict[str, IpAssignment] = {
        a.observed_ip: a for a in assignments if a.observed_ip and a.observed_ip != a.ip
    }
    discovered = {
        h.last_ip: h
        for h in db.scalars(
            select(DiscoveredHost).where(DiscoveredHost.status.in_(["pending", "ignored"]))
        )
        if h.last_ip
    }

    addresses = []
    for host in net.hosts():
        ip, ip_int = str(host), int(host)
        zone = addressing.zone_containing(network, ip_int)
        entry = AddressOut(
            ip=ip,
            zone_id=zone.id if zone else None,
            zone_name=zone.name if zone else None,
            status="free",
        )
        assignment = by_int.get(ip_int)
        squatter = observed_by.get(ip)
        if assignment is not None:
            device = assignment.interface.device
            entry.status = "assigned"
            entry.device_id, entry.device_name = device.id, device.name
            entry.interface_id = assignment.interface_id
            if assignment.observed_ip and assignment.observed_ip != ip:
                entry.status = "anomaly"
                entry.note = f"保留未生效，實際使用 {assignment.observed_ip}"
            elif squatter is not None and squatter.interface.device_id != device.id:
                entry.status = "anomaly"
                entry.note = f"被「{squatter.interface.device.name}」實際使用"
        elif squatter is not None:
            device = squatter.interface.device
            entry.status = "anomaly"
            entry.device_id, entry.device_name = device.id, device.name
            entry.note = f"被「{device.name}」實際使用（其保留 IP 為 {squatter.ip}）"
        elif ip in discovered:
            entry.status = "unregistered"
            entry.discovered_id = discovered[ip].id
            entry.note = f"未登記設備 {discovered[ip].mac}"
        addresses.append(entry)

    zones = []
    for zone in network.zones:
        total = zone.end_int - zone.start_int + 1
        assigned = sum(1 for i in by_int if zone.start_int <= i <= zone.end_int)
        zones.append(
            ZoneStats(
                zone_id=zone.id,
                name=zone.name,
                range_label=addressing.zone_range_label(zone),
                total=total,
                assigned=assigned,
                available=total - assigned,
            )
        )
    outside = [a for a in addresses if a.zone_id is None]
    outside_assigned = sum(1 for a in outside if int(ipaddress.IPv4Address(a.ip)) in by_int)
    zones.append(
        ZoneStats(
            zone_id=None,
            name="不屬任何分區",
            range_label=None,
            total=len(outside),
            assigned=outside_assigned,
            available=len(outside) - outside_assigned,
        )
    )
    return NetworkOverviewOut(
        network_id=network.id,
        name=network.name,
        cidr=network.cidr,
        addresses=addresses,
        zones=zones,
    )
