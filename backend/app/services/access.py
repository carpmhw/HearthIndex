"""存取網址的正規化與路徑解析，供網址管理、服務摘要、Tunnel 反查與關聯圖共用。"""

import ipaddress
import json
import re
from typing import NamedTuple
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.errors import AppError
from app.models import (
    AccessEndpoint,
    AccessReview,
    AccessRoute,
    NginxLocation,
    NginxSite,
    Service,
    ServicePort,
    Tunnel,
)
from app.services.nginx_routing import match_location
from app.services.secrets_guard import ensure_no_secret

DEFAULT_PORTS = {"http": 80, "https": 443}
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"^{_LABEL}(?:\.{_LABEL})*$")


class UrlKey(NamedTuple):
    scheme: str
    host: str
    port: int
    path: str


# 解析並正規化一個入口網址；不合法時拋出帶中文說明的 ValueError，由呼叫端轉成 422 或待確認紀錄。
# 協定與主機轉小寫、IP 轉標準形式、Port 補預設值；路徑照原樣保留（區分大小寫、保留尾斜線），
# 不接受帳密、查詢字串與片段，避免把憑證或易變參數當成入口的一部分。
def parse_endpoint_url(raw: str) -> UrlKey:
    value = raw.strip()
    if not value or any(ch.isspace() for ch in value):
        raise ValueError("網址不可包含空白")
    parts = urlsplit(value)
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise ValueError("網址需以 http:// 或 https:// 開頭")
    if "@" in parts.netloc:
        raise ValueError("網址不可包含帳號密碼")
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ValueError("網址不可包含查詢字串或 # 片段")
    host = parts.hostname
    if not host:
        raise ValueError("缺少網域名稱或 IP")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        # 全由數字與點組成卻不是合法 IP（例如前導零 192.168.050.1）不當成網域，避免同一台主機有兩種寫法
        if re.fullmatch(r"[\d.]+", host):
            raise ValueError("IP 格式不正確") from None
        if not _DOMAIN.match(host) or len(host) > 253:
            raise ValueError("網域名稱格式不正確") from None
    try:
        port = parts.port
    except ValueError:
        raise ValueError("Port 需介於 1–65535") from None
    if port is None:
        port = DEFAULT_PORTS[scheme]
    elif not 1 <= port <= 65535:
        raise ValueError("Port 需介於 1–65535")
    path = parts.path or "/"
    if len(path) > 255:
        raise ValueError("路徑過長")
    return UrlKey(scheme, host, port, path)


# 由正規化欄位組出完整網址；預設 Port 省略，IPv6 加上方括號。可直接傳入 AccessEndpoint 的欄位。
def endpoint_url(key: UrlKey) -> str:
    host = f"[{key.host}]" if ":" in key.host else key.host
    port = "" if DEFAULT_PORTS[key.scheme] == key.port else f":{key.port}"
    return f"{key.scheme}://{host}{port}{key.path}"


# 主機是否為 IP（決定是否有 DNS、Proxy 與 Access 設定）
def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


# ── 路徑解析（服務摘要、Tunnel 反查、追蹤與關聯圖共用）──


class Target(NamedTuple):
    # 有效網址：經站台展開子 Location 時以子規則路徑取代網址路徑，不重複串接
    url: str
    path: str
    location: NginxLocation | None
    service: Service | None


# 一條路徑實際抵達的目標。直接連線與 Tunnel 只看路徑本身指定的服務（可能沒有）；
# 經站台時先以網址路徑做最長前綴比對，再展開網址路徑底下更具體的子 Location，各自成為一個目標。
# 沒有匹配的規則仍回傳一個沒有服務的目標，保留已知路段；只填 upstream 位址的規則不猜測服務。
def route_targets(route: AccessRoute) -> list[Target]:
    endpoint = route.endpoint
    key = UrlKey(endpoint.scheme, endpoint.host, endpoint.port, endpoint.path)
    base = endpoint_url(key)
    if route.nginx_site is None:
        return [Target(base, key.path, None, route.service)]
    matched = match_location(route.nginx_site, key.path)
    targets = [Target(base, key.path, matched, matched.service if matched else None)]
    for location in route.nginx_site.locations:
        if len(location.path) > len(key.path) and location.path.startswith(key.path):
            child = key._replace(path=location.path)
            targets.append(Target(endpoint_url(child), location.path, location, location.service))
    return targets


# 一次載入所有路徑與其關聯，避免逐筆查詢
def load_routes(db: Session) -> list[AccessRoute]:
    return list(
        db.scalars(
            select(AccessRoute)
            .options(
                selectinload(AccessRoute.endpoint),
                selectinload(AccessRoute.service),
                selectinload(AccessRoute.service_port),
                selectinload(AccessRoute.tunnel),
                selectinload(AccessRoute.nginx_site)
                .selectinload(NginxSite.locations)
                .selectinload(NginxLocation.service),
                selectinload(AccessRoute.nginx_site)
                .selectinload(NginxSite.locations)
                .selectinload(NginxLocation.service_port),
            )
            .order_by(AccessRoute.id)
        )
    )


# 服務 id → 抵達該服務的（路徑, 目標）清單；同一路徑的同一有效網址只算一次。
# 待確認紀錄不是路徑，自然不計入。
def service_access_map(db: Session) -> dict[int, list[tuple[AccessRoute, Target]]]:
    result: dict[int, list[tuple[AccessRoute, Target]]] = {}
    for route in load_routes(db):
        seen: set[str] = set()
        for target in route_targets(route):
            if target.service is None or target.url in seen:
                continue
            seen.add(target.url)
            result.setdefault(target.service.id, []).append((route, target))
    return result


# 由抵達服務的路徑推導摘要範圍：未設定／僅內網／僅外網／內外網皆可
def access_scope(entries: list[tuple[AccessRoute, Target]]) -> str:
    scopes = {route.scope for route, _ in entries}
    if not scopes:
        return "none"
    return "both" if len(scopes) == 2 else scopes.pop()


# 連線方式篩選：「經 Nginx」「經 Tunnel」都包含 Tunnel + Nginx
VIA_METHODS = {
    "direct": {"direct"},
    "nginx": {"nginx", "tunnel_nginx"},
    "tunnel": {"tunnel", "tunnel_nginx"},
}


# 服務是否符合範圍與方式篩選。兩者同時指定時，必須由同一條路徑同時符合（內外網皆可則內外各需一條符合方式的路徑），
# 避免「內網走 Tunnel、外網走直連」被誤判成外網經 Tunnel。
def matches_filters(
    entries: list[tuple[AccessRoute, Target]], scope: str | None, via: str | None
) -> bool:
    routes = [r for r, _ in entries if via is None or r.method in VIA_METHODS[via]]
    if scope is None:
        return bool(routes) if via else True
    if scope == "unset":
        return not entries and via is None
    if scope == "both":
        return {"internal", "external"} <= {r.scope for r in routes}
    return any(r.scope == scope for r in routes)


# ── 路徑寫入規則 ──

# 各連線方式必填與不適用的關聯欄位；不適用的欄位有值時 422，避免切換方式後殘留矛盾的關聯。
# 經站台時目標服務與其埠都由 Location 決定，路徑本身不能另外指定。
_METHOD_FIELDS = {
    "direct": {"required": set(), "forbidden": {"nginx_site_id", "tunnel_id"}},
    "nginx": {
        "required": {"nginx_site_id"},
        "forbidden": {"service_id", "service_port_id", "tunnel_id", "internal_address"},
    },
    "tunnel": {"required": {"tunnel_id", "internal_address"}, "forbidden": {"nginx_site_id"}},
    "tunnel_nginx": {
        "required": {"tunnel_id", "internal_address", "nginx_site_id"},
        "forbidden": {"service_id", "service_port_id"},
    },
}
_FIELD_LABELS = {
    "service_id": "服務",
    "service_port_id": "服務埠",
    "nginx_site_id": "Nginx 站台",
    "tunnel_id": "Tunnel",
    "internal_address": "內部位址",
}
METHOD_LABELS = {
    "direct": "直接連線",
    "nginx": "Nginx",
    "tunnel": "Tunnel",
    "tunnel_nginx": "Tunnel + Nginx",
}


# 檢查一條路徑的欄位組合並回傳要寫入的值；所有錯誤都在寫入前拋出（422 標出欄位），不留下部分資料。
# IP 網址沒有 DNS、Proxy 與 Access；網域未填 DNS 代管時記為「不詳」，不推定為 Cloudflare。
# Cloudflare Proxy 只適用 Cloudflare DNS 的直接連線與 Nginx；Tunnel 一律經 Cloudflare，不提供灰雲選項。
def route_values(db: Session, host: str, body: dict) -> dict:
    rules = _METHOD_FIELDS[body["method"]]
    method = METHOD_LABELS[body["method"]]
    for field in sorted(rules["required"]):
        if body[field] is None:
            raise AppError(
                422, "route_field_required", f"{method}需要指定{_FIELD_LABELS[field]}", field=field
            )
    for field in sorted(rules["forbidden"]):
        if body[field] is not None:
            message = (
                f"經 Nginx 站台時{_FIELD_LABELS[field]}由 Location 決定，不能另外指定"
                if field in ("service_id", "service_port_id")
                else f"{method}不使用{_FIELD_LABELS[field]}"
            )
            raise AppError(422, "route_field_not_applicable", message, field=field)
    if (
        body["method"] == "direct"
        and body["service_id"] is None
        and body["internal_address"] is None
    ):
        raise AppError(
            422, "route_field_required", "直接連線需要指定服務或內部位址", field="service_id"
        )
    for field, model, label in [
        ("service_id", Service, "服務"),
        ("nginx_site_id", NginxSite, "Nginx 站台"),
        ("tunnel_id", Tunnel, "Tunnel"),
    ]:
        if body[field] is not None and db.get(model, body[field]) is None:
            raise AppError(422, "invalid_reference", f"{label}不存在", field=field)
    ensure_port_of_service(db, body["service_id"], body["service_port_id"])
    values = dict(body)
    if is_ip(host):
        for field in ("dns_provider", "cf_proxy"):
            if values[field] is not None:
                raise AppError(
                    422, "dns_not_applicable", "IP 網址沒有 DNS 代管或 Cloudflare 設定", field=field
                )
        if values["access_protected"]:
            raise AppError(
                422,
                "dns_not_applicable",
                "IP 網址無法使用 Cloudflare Access",
                field="access_protected",
            )
        return values
    values["dns_provider"] = values["dns_provider"] or "unknown"
    proxy_applies = values["dns_provider"] == "cloudflare" and values["method"] in (
        "direct",
        "nginx",
    )
    if proxy_applies and values["cf_proxy"] is None:
        raise AppError(
            422, "route_field_required", "Cloudflare DNS 需要選擇橘雲或灰雲", field="cf_proxy"
        )
    if not proxy_applies and values["cf_proxy"] is not None:
        message = (
            "Tunnel 一律經 Cloudflare，不提供灰雲直連"
            if values["method"] in ("tunnel", "tunnel_nginx")
            else "只有 Cloudflare DNS 才有橘雲／灰雲設定"
        )
        raise AppError(422, "dns_not_applicable", message, field="cf_proxy")
    return values


# 指定的目標埠必須屬於同時指定的服務；沒有服務時不能選埠。改選服務時舊的埠選擇不會被沿用，
# 用戶端仍送出原服務的埠就 422。路徑與 Location 共用，錯誤標在 service_port_id。
def ensure_port_of_service(db: Session, service_id: int | None, port_id: int | None) -> None:
    if port_id is None:
        return
    if service_id is None:
        raise AppError(
            422, "route_field_required", "指定服務埠前需先選擇服務", field="service_port_id"
        )
    port = db.get(ServicePort, port_id)
    if port is None or port.service_id != service_id:
        raise AppError(422, "invalid_reference", "服務埠不屬於所選服務", field="service_port_id")


# 路徑的比對身分：所有有效欄位（含空值），不含備註與 id；同一網址下身分相同即為重複
def route_identity(values: dict) -> tuple:
    return tuple(values.get(field) for field in ROUTE_FIELDS)


ROUTE_FIELDS = (
    "scope",
    "method",
    "dns_provider",
    "cf_proxy",
    "access_protected",
    "internal_address",
    "service_id",
    "service_port_id",
    "nginx_site_id",
    "tunnel_id",
)


# ── 網址與路徑的寫入（網址管理、待確認核對、內網建議共用）──


# 路徑所屬網址的完整網址
def route_url(route: AccessRoute) -> str:
    e = route.endpoint
    return endpoint_url(UrlKey(e.scheme, e.host, e.port, e.path))


# 依正規化欄位找既有網址；沒有時回傳 None
def find_endpoint(db: Session, key: UrlKey) -> AccessEndpoint | None:
    return db.scalar(
        select(AccessEndpoint).where(
            AccessEndpoint.scheme == key.scheme,
            AccessEndpoint.host == key.host,
            AccessEndpoint.port == key.port,
            AccessEndpoint.path == key.path,
        )
    )


# 檢查一條路徑並附加到網址；與同網址其他路徑的有效欄位（含空值）完全相同時 409。
# 只修改記憶體中的物件，由呼叫端以 commit_access() 統一提交，讓多步驟操作同進退；
# field_prefix 讓巢狀輸入（例如 routes.0.）的錯誤標到正確欄位。
def attach_route(
    db: Session, endpoint: AccessEndpoint, route: AccessRoute, body: dict, field_prefix: str = ""
) -> None:
    try:
        values = route_values(db, endpoint.host, body)
        ensure_no_secret(values["internal_address"], "internal_address")
        ensure_no_secret(values["notes"], "notes")
    except AppError as error:
        if field_prefix and error.field:
            error.field = f"{field_prefix}{error.field}"
        raise
    identity = route_identity(values)
    for other in endpoint.routes:
        if (
            other is not route
            and route_identity({f: getattr(other, f) for f in ROUTE_FIELDS}) == identity
        ):
            raise AppError(
                409, "duplicate_route", "此網址已有完全相同的路徑", field=f"{field_prefix}method"
            )
    for key, value in values.items():
        setattr(route, key, value)
    if route not in endpoint.routes:
        endpoint.routes.append(route)


# 提交網址與路徑的變更；並行寫入造成網址唯一鍵衝突時回 409
def commit_access(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "duplicate_endpoint", "已有相同的存取網址", field="url") from None


# 刪除通道或站台前，列出仍參照它的存取網址（路徑）與待確認紀錄；同一網址只列一次
def access_references(db: Session, route_column, review_column, target_id: int) -> list[dict]:
    refs: dict[int, dict] = {}
    for route in db.scalars(select(AccessRoute).where(route_column == target_id)):
        refs.setdefault(
            route.endpoint_id,
            {"kind": "存取網址", "id": route.endpoint_id, "name": route_url(route)},
        )
    conflicts = sorted(refs.values(), key=lambda c: c["name"])
    conflicts += [
        {"kind": "待確認紀錄", "id": review.id, "name": review_label(review)}
        for review in db.scalars(select(AccessReview).where(review_column == target_id))
    ]
    return conflicts


# 待確認紀錄的顯示名稱：優先用原始的主機名稱或公開網址，再退回服務名稱
def review_label(review: AccessReview) -> str:
    original = json.loads(review.original)
    return (
        original.get("hostname")
        or original.get("direct_public_url")
        or original.get("name")
        or "舊入口"
    )
