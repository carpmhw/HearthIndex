"""存取位址與設備 IP 配置的差異核對。

只比對有明確主機關聯的三類位址，以設備「已配置」的 IP 為準（掃描觀測到的 IP 不算）：
- 直接連線：網址本身與內部位址，目標是路徑指定服務的主機。
- Location upstream：目標是規則綁定服務的主機。
- Tunnel 內部位址：直連服務時是服務主機；經 Nginx 時是站台主機（不是 Connector 或後端服務）。
差異只供人工核對：使用者可保留原值或選候選 IP 更新本機紀錄，不會改動外部系統或歷史快照。
"""

import ipaddress
import json
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.errors import AppError
from app.models import AccessEndpoint, AccessRoute, Device, Interface, IpAssignment, NginxLocation
from app.services.access import (
    ROUTE_FIELDS,
    UrlKey,
    endpoint_url,
    find_endpoint,
    load_routes,
    route_identity,
    route_url,
)


@dataclass
class AddressIssue:
    kind: str  # route | location
    record_id: int
    field: str  # url | internal_address | upstream
    value: str
    ip: str
    device: Device
    candidates: list[str]
    fingerprint: str
    held: bool
    context: str
    scope: str | None


# 取出位址中的 IP 主機；網域、容器名稱、localhost、回環與未指定位址都不推定換址，回傳 None。
# 內部位址可能沒寫協定（例如 192.168.50.10:80），補上 http:// 再解析。
def address_ip(value: str | None) -> str | None:
    if not value:
        return None
    parts = urlsplit(value if "://" in value else f"http://{value}")
    try:
        ip = ipaddress.ip_address(parts.hostname or "")
    except ValueError:
        return None
    if ip.is_loopback or ip.is_unspecified:
        return None
    return str(ip)


# 只替換位址中的主機 IP，保留協定、Port、路徑與原本有沒有寫協定
def replace_ip(value: str, new_ip: str) -> str:
    has_scheme = "://" in value
    parts = urlsplit(value if has_scheme else f"http://{value}")
    host = f"[{new_ip}]" if ":" in new_ip else new_ip
    netloc = f"{host}:{parts.port}" if parts.port else host
    rebuilt = urlunsplit(parts._replace(netloc=netloc))
    return rebuilt if has_scheme else rebuilt.removeprefix("http://")


# 設備已配置的 IP（依位址排序）；只用配置，不用掃描觀測值
def configured_ips(db: Session, device_id: int) -> list[str]:
    return list(
        db.scalars(
            select(IpAssignment.ip)
            .join(Interface)
            .where(Interface.device_id == device_id)
            .order_by(IpAssignment.ip_int)
            .distinct()
        )
    )


# 讀出紀錄上已保留的差異指紋
def _holds(raw: str | None) -> list[str]:
    return json.loads(raw) if raw else []


# 找出所有差異。指紋＝欄位、原 IP、目標設備與排序後的配置集合；保留紀錄中的指紋相同才算已保留，
# 因此主機配置再次改變（或恢復一致後又改）時會重新提示。include_held 為 False 時不列已保留的差異。
def find_issues(db: Session, include_held: bool = False) -> list[AddressIssue]:
    issues: list[AddressIssue] = []
    ip_cache: dict[int, list[str]] = {}

    # 比對一個位址：只有 IP、目標設備有配置且原 IP 不在配置中時才算差異
    def check(kind, record, field, value, device, context, scope):
        ip = address_ip(value)
        if ip is None or device is None:
            return
        ips = ip_cache.setdefault(device.id, configured_ips(db, device.id))
        if not ips or ip in ips:
            return
        fingerprint = f"{field}|{ip}|{device.id}|{','.join(ips)}"
        held = fingerprint in _holds(record.address_holds)
        if held and not include_held:
            return
        issues.append(
            AddressIssue(
                kind, record.id, field, value, ip, device, ips, fingerprint, held, context, scope
            )
        )

    for route in load_routes(db):
        url = route_url(route)
        if route.method == "direct" and route.service is not None:
            check("route", route, "url", url, route.service.host, url, route.scope)
            check(
                "route", route, "internal_address", route.internal_address,
                route.service.host, url, route.scope,
            )  # fmt: skip
        elif route.method == "tunnel" and route.service is not None:
            check(
                "route", route, "internal_address", route.internal_address,
                route.service.host, url, route.scope,
            )  # fmt: skip
        elif route.method == "tunnel_nginx":
            check(
                "route", route, "internal_address", route.internal_address,
                route.nginx_site.host, url, route.scope,
            )  # fmt: skip
    locations = db.scalars(
        select(NginxLocation)
        .where(NginxLocation.service_id.is_not(None), NginxLocation.upstream.is_not(None))
        .options(selectinload(NginxLocation.site), selectinload(NginxLocation.service))
        .order_by(NginxLocation.id)
    )
    for location in locations:
        site = location.site
        check(
            "location", location, "upstream", location.upstream, location.service.host,
            f"{site.server_name}:{site.listen_port} {location.path}", None,
        )  # fmt: skip
    return issues


# 找出指定紀錄與欄位目前的差異（含已保留的）；已不存在差異時 404，避免依過期畫面修改
def current_issue(db: Session, kind: str, record_id: int, field: str) -> AddressIssue:
    for issue in find_issues(db, include_held=True):
        if (issue.kind, issue.record_id, issue.field) == (kind, record_id, field):
            return issue
    raise AppError(404, "not_found", "這筆位址已沒有差異，請重新整理")


# 差異所屬的路徑或 Location 紀錄
def _record(db: Session, issue: AddressIssue) -> AccessRoute | NginxLocation:
    model = AccessRoute if issue.kind == "route" else NginxLocation
    return db.get(model, issue.record_id)


# 保留原值：把目前的差異指紋記在紀錄上，同一差異不再提示；位址本身不變
def hold(db: Session, issue: AddressIssue) -> None:
    record = _record(db, issue)
    holds = _holds(record.address_holds)
    if issue.fingerprint not in holds:
        record.address_holds = json.dumps([*holds, issue.fingerprint])
    db.commit()


# 確認更新：只替換主機 IP（保留協定、Port、路徑），新 IP 必須是目前的候選之一。
# 直接連線的網址本身改變時，只把這一條路徑移到新網址（已有相符網址就沿用），同網址的其他路徑留在原址；
# 新網址已有完全相同的路徑時 409，不做任何修改。歷史快照與外部系統都不受影響。
def apply(db: Session, issue: AddressIssue, new_ip: str) -> None:
    if new_ip not in issue.candidates:
        raise AppError(422, "invalid_candidate", "請從主機目前配置的 IP 中選擇", field="ip")
    record = _record(db, issue)
    if issue.field == "url":
        route: AccessRoute = record
        old = route.endpoint
        key = UrlKey(old.scheme, new_ip, old.port, old.path)
        target = find_endpoint(db, key)
        if target is not None:
            identity = route_identity({f: getattr(route, f) for f in ROUTE_FIELDS})
            for other in target.routes:
                if route_identity({f: getattr(other, f) for f in ROUTE_FIELDS}) == identity:
                    raise AppError(
                        409,
                        "duplicate_route",
                        f"{endpoint_url(key)} 已有完全相同的路徑",
                        conflicts=[
                            {"kind": "存取網址", "id": target.id, "name": endpoint_url(key)}
                        ],
                    )
        else:
            target = AccessEndpoint(**key._asdict())
            db.add(target)
        route.endpoint = target
    else:
        setattr(record, issue.field, replace_ip(issue.value, new_ip))
    holds = [h for h in _holds(record.address_holds) if not h.startswith(f"{issue.field}|")]
    record.address_holds = json.dumps(holds) if holds else None
    db.commit()
