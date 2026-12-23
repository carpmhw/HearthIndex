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
from sqlalchemy.orm import Session

from app.errors import AppError
from app.models import (
    AccessEndpoint,
    AccessRoute,
    Device,
    Interface,
    IpAssignment,
    NginxLocation,
    NginxSite,
    Service,
)
from app.services.access import (
    ROUTE_FIELDS,
    UrlKey,
    endpoint_url,
    find_endpoint,
    route_identity,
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


# 多台設備已配置的 IP（各自依位址排序）；只用配置，不用掃描觀測值。沒有配置的設備不在結果中
def configured_ips(db: Session, device_ids: set[int]) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    rows = db.execute(
        select(Interface.device_id, IpAssignment.ip)
        .join(IpAssignment.interface)
        .where(Interface.device_id.in_(device_ids))
        .order_by(IpAssignment.ip_int)
        .distinct()
    )
    for device_id, ip in rows:
        result.setdefault(device_id, []).append(ip)
    return result


# 讀出紀錄上已保留的差異指紋
def _holds(raw: str | None) -> list[str]:
    return json.loads(raw) if raw else []


# 找出所有差異。指紋＝欄位、原 IP、目標設備與排序後的配置集合；保留紀錄中的指紋相同才算已保留，
# 因此主機配置再次改變（或恢復一致後又改）時會重新提示。include_held 為 False 時不列已保留的差異。
# 首頁每次載入都會執行，所以只查比對需要的欄位（不用 load_routes 載入整串 Location 與連接埠），
# 收集要比對的位址後再整批讀取主機與配置，不逐筆查詢。
def find_issues(db: Session, include_held: bool = False) -> list[AddressIssue]:
    checks: list[tuple] = []

    # 收集一個待比對的位址；不是 IP 的位址不推定換址，直接略過
    def check(kind, record_id, holds, field, value, device_id, context, scope):
        ip = address_ip(value)
        if ip is not None:
            checks.append((kind, record_id, holds, field, value, ip, device_id, context, scope))

    routes = db.execute(
        select(
            AccessRoute.id, AccessRoute.method, AccessRoute.scope, AccessRoute.internal_address,
            AccessRoute.address_holds, AccessEndpoint.scheme, AccessEndpoint.host,
            AccessEndpoint.port, AccessEndpoint.path, Service.host_device_id.label("service_host"),
            NginxSite.host_device_id.label("site_host"),
        )
        .join(AccessRoute.endpoint)
        .outerjoin(AccessRoute.service)
        .outerjoin(AccessRoute.nginx_site)
        .order_by(AccessRoute.id)
    )  # fmt: skip
    for r in routes:
        url = endpoint_url(UrlKey(r.scheme, r.host, r.port, r.path))
        if r.method == "direct" and r.service_host is not None:
            check("route", r.id, r.address_holds, "url", url, r.service_host, url, r.scope)
        # 經 Nginx 時內部位址指向站台主機；只經 Nginx 而沒有 Tunnel 的路徑沒有可比對的內部位址
        target = {
            "direct": r.service_host, "tunnel": r.service_host, "tunnel_nginx": r.site_host,
        }.get(r.method)  # fmt: skip
        if target is not None:
            check(
                "route", r.id, r.address_holds, "internal_address", r.internal_address,
                target, url, r.scope,
            )  # fmt: skip
    locations = db.execute(
        select(
            NginxLocation.id, NginxLocation.path, NginxLocation.upstream,
            NginxLocation.address_holds, NginxSite.server_name, NginxSite.listen_port,
            Service.host_device_id,
        )
        .join(NginxLocation.site)
        .join(NginxLocation.service)
        .where(NginxLocation.upstream.is_not(None))
        .order_by(NginxLocation.id)
    )  # fmt: skip
    for r in locations:
        check(
            "location", r.id, r.address_holds, "upstream", r.upstream, r.host_device_id,
            f"{r.server_name}:{r.listen_port} {r.path}", None,
        )  # fmt: skip

    device_ids = {c[6] for c in checks}
    ips_by_device = configured_ips(db, device_ids)
    devices = {d.id: d for d in db.scalars(select(Device).where(Device.id.in_(device_ids)))}
    issues: list[AddressIssue] = []
    for kind, record_id, holds, field, value, ip, device_id, context, scope in checks:
        # 目標設備有配置且原 IP 不在配置中時才算差異
        ips = ips_by_device.get(device_id, [])
        if not ips or ip in ips:
            continue
        fingerprint = f"{field}|{ip}|{device_id}|{','.join(ips)}"
        held = fingerprint in _holds(holds)
        if held and not include_held:
            continue
        issues.append(
            AddressIssue(
                kind, record_id, field, value, ip, devices[device_id], ips, fingerprint, held,
                context, scope,
            )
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
