import re
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AccessEndpoint,
    AccessRoute,
    Device,
    Interface,
    IpAssignment,
    NginxLocation,
    NginxSite,
    Service,
    ServicePort,
    Tunnel,
)
from app.services.access import UrlKey, endpoint_url
from app.services.secrets_guard import find_secret

Kind = Literal["device", "interface", "service", "access", "nginx", "tunnel"]


class SearchItem(BaseModel):
    id: int
    label: str
    context: str
    matched_field: str
    owner_id: int


class SearchGroup(BaseModel):
    kind: Kind
    total: int
    items: list[SearchItem]


# 代理目標是自由文字；只比對位址，避免以命中與否推知帳密、查詢參數或片段。
def searchable_address(value: str | None) -> str | None:
    if not value or find_secret(value):
        return None
    address = value.partition("?")[0].partition("#")[0]
    if "@" in address:
        scheme = re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", address)
        address = (scheme[0] if scheme else "") + address.rsplit("@", 1)[-1]
    return address


# 僅投影可搜尋欄位；家用規模逐類比對，避免把快照、備註與認證內容帶進搜尋。
def search(db: Session, q: str) -> list[SearchGroup]:
    needle = q.casefold()
    compact = re.sub(r"[:.\s-]", "", needle)
    hits: dict[Kind, dict[int, tuple[int, SearchItem]]] = {}

    # 多網卡、多埠或多路徑命中同筆時保留最精確的原因，字面比對不解讀 SQL 萬用字元。
    def match(
        kind: Kind,
        key: int,
        label: str,
        context: str,
        field: str,
        value: str | int | None,
        owner: int | None = None,
        *,
        exact: bool = False,
    ):
        if value is None:
            return
        text = str(value).casefold()
        if text == needle or (field == "MAC" and text.replace(":", "") == compact):
            rank = 0
        elif exact or needle not in text:
            return
        else:
            rank = 1 if text.startswith(needle) else 2
        group = hits.setdefault(kind, {})
        if key not in group or rank < group[key][0]:
            group[key] = (
                rank,
                SearchItem(
                    id=key,
                    label=label,
                    context=context,
                    matched_field=field,
                    owner_id=owner if owner is not None else key,
                ),
            )

    hosts = {}
    for key, name, model, serial in db.execute(
        select(Device.id, Device.name, Device.model, Device.serial_number)
    ):
        hosts[key] = name
        for field, val in (("設備名稱", name), ("型號", model), ("序號", serial)):
            match("device", key, name, model or "", field, val)

    by_ip = set()
    for key, host, label, mac, ip in db.execute(
        select(Interface.id, Interface.device_id, Interface.label, Interface.mac, IpAssignment.ip)
        .outerjoin(IpAssignment)
        .order_by(Interface.id, IpAssignment.id)
    ):
        name = hosts[host]
        match("device", host, name, "", "配置 IP", ip)
        match("interface", key, label or "網卡", name, "MAC", mac, host)
        match("interface", key, label or "網卡", name, "配置 IP", ip, host)
        if ip == needle:
            by_ip.add(host)

    for key, name, host, port, container in db.execute(
        select(
            Service.id,
            Service.name,
            Service.host_device_id,
            ServicePort.host_port,
            ServicePort.container_port,
        )
        .outerjoin(ServicePort)
        .order_by(Service.id, ServicePort.id)
    ):
        match("service", key, name, hosts[host], "服務名稱", name)
        match("service", key, name, hosts[host], "主機埠", port, exact=True)
        match("service", key, name, hosts[host], "容器埠", container, exact=True)
        if host in by_ip:
            match("service", key, name, hosts[host], "主機 IP", needle)

    for key, scheme, host, port, path in db.execute(
        select(
            AccessEndpoint.id,
            AccessEndpoint.scheme,
            AccessEndpoint.host,
            AccessEndpoint.port,
            AccessEndpoint.path,
        )
    ):
        url = endpoint_url(UrlKey(scheme, host, port, path))
        match("access", key, url, "", "存取網址", url)

    for key, name, host, upstream in db.execute(
        select(
            NginxSite.id, NginxSite.server_name, NginxSite.host_device_id, NginxLocation.upstream
        ).outerjoin(NginxLocation)
    ):
        match("nginx", key, name, hosts[host], "站台名稱", name)
        match("nginx", key, name, hosts[host], "upstream", searchable_address(upstream))

    for key, name, address in db.execute(
        select(Tunnel.id, Tunnel.name, AccessRoute.internal_address).outerjoin(AccessRoute)
    ):
        match("tunnel", key, name, "", "Tunnel 名稱", name)
        match("tunnel", key, name, "", "內部位址", searchable_address(address))

    results = []
    for kind in ("device", "interface", "service", "access", "nginx", "tunnel"):
        if kind in hits:
            ordered = sorted(
                hits[kind].values(), key=lambda r: (r[0], r[1].label.casefold(), r[1].id)
            )
            results.append(
                SearchGroup(kind=kind, total=len(ordered), items=[i for _, i in ordered[:10]])
            )
    return results
