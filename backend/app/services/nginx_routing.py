"""Nginx Location 的前綴比對，供存取路徑解析使用。

只處理明確登記的前綴規則，不解析設定快照，也不模擬正規表示式或 rewrite。
"""

from app.models import NginxLocation, NginxSite


# 依前綴長度由長到短找出第一條符合請求路徑的規則（與 Nginx 前綴比對一致）；沒有符合時回傳 None。
# 比對區分大小寫，路徑照登記值使用，不補尾斜線。
def match_location(site: NginxSite, request_path: str) -> NginxLocation | None:
    for location in sorted(site.locations, key=lambda loc: len(loc.path), reverse=True):
        if request_path.startswith(location.path):
            return location
    return None
