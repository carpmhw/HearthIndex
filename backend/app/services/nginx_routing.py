"""Nginx Location 的解析規則，供服務反查、Tunnel 對外路徑與關聯圖共用。

只處理明確登記的前綴規則，不解析設定快照，也不模擬正規表示式或 rewrite。
"""

from dataclasses import dataclass

from app.models import NginxLocation, NginxSite, Service, TunnelHostname


# 依前綴長度由長到短找出第一條符合請求路徑的規則（與 Nginx 前綴比對一致）；沒有符合時回傳 None。
# 比對區分大小寫，路徑照登記值使用，不補尾斜線。
def match_location(site: NginxSite, request_path: str) -> NginxLocation | None:
    for location in sorted(site.locations, key=lambda loc: len(loc.path), reverse=True):
        if request_path.startswith(location.path):
            return location
    return None


@dataclass
class HostnameTarget:
    service: Service | None
    # 公開網址手選的服務與站台根路徑綁定的服務不同時，記下根路徑的服務供標示「待核對」
    conflict: Service | None


# 公開網址最終指向的服務。過渡期保留舊的手選服務（第 4 期再核對），不以規則覆寫；
# 未手選時只以根路徑 `/` 比對站台規則，不從子路徑規則任取一條。
def hostname_target(record: TunnelHostname) -> HostnameTarget:
    root = match_location(record.nginx_site, "/") if record.nginx_site else None
    root_service = root.service if root else None
    if record.service is None:
        return HostnameTarget(service=root_service, conflict=None)
    differs = root_service is not None and root_service.id != record.service.id
    return HostnameTarget(service=record.service, conflict=root_service if differs else None)
